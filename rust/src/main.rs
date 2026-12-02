mod client;
mod config;
mod display;
mod failsafe;
mod mcp;
mod power;
mod relay;
mod server;
mod state;

use crate::client::{AwayModeClient, ClientConfig};
use crate::config::{default_config_path, default_socket_path, load_config, save_config, Config};
use crate::display::create_display_backend;
use crate::failsafe::FailsafeMonitor;
use crate::power::{PowerController, PowerManager};
use crate::relay::{load_or_create_identity, render_qr_terminal, request_pairing_code, RelayAgent};
use crate::server::HttpServerHandle;
#[cfg(unix)]
use crate::server::UnixServerHandle;
use crate::state::{Mode, StateManager};
use anyhow::Result;
use clap::{Parser, Subcommand};
use std::path::PathBuf;
use std::process::Command;
use std::sync::Arc;
use std::time::Duration;
use tracing::{error, info};

#[derive(Parser)]
#[command(name = "away-mode", version, about = "Ubuntu/Windows Remote Control Mode & Physical Monitor Failsafe")]
struct Cli {
    #[arg(long, global = true, help = "Path to config.toml")]
    config: Option<PathBuf>,

    #[arg(long, global = true, help = "Daemon HTTP URL (e.g. http://100.64.0.1:8765)")]
    url: Option<String>,

    #[arg(long, global = true, help = "Webhook X-Token")]
    token: Option<String>,

    #[arg(long, global = true, help = "SSH target for remote control")]
    ssh: Option<String>,

    #[command(subcommand)]
    command: Commands,
}

#[derive(Subcommand)]
enum Commands {
    /// Run background daemon
    Daemon,
    /// Enable Away Mode: turn physical monitor OFF
    On,
    /// End Away Mode: turn physical monitor ON
    Off,
    /// Toggle physical monitor between ON and OFF
    Toggle,
    /// Show display, power telemetry, and savings state
    Status,
    /// Set REMOTE power profile (adaptive, power-saver, balanced, performance, none)
    SetPowerProfile { profile: String },
    /// Generate a 6-digit pairing code and QR for mobile/web pairing
    Pair {
        #[arg(long, help = "Override Cloudflare Relay URL")]
        relay: Option<String>,
    },
    /// Create default config.toml if missing
    InitConfig,
    /// Run stdio MCP server for AI agents
    Mcp,
    /// Open local Web Control UI
    Gui,
    /// Uninstall away-mode service, binary, and desktop entry
    Uninstall {
        #[arg(long, help = "Also remove config and system rules")]
        purge: bool,
    },
}

fn build_client(cli: &Cli, cfg: &Config) -> AwayModeClient {
    let mut c = ClientConfig::from_env();
    if let Some(u) = &cli.url {
        c.url = u.clone();
    }
    if let Some(t) = &cli.token {
        c.token = t.clone();
    } else if c.token.is_empty() && !cfg.server.token.is_empty() {
        c.token = cfg.server.token.clone();
    }
    if let Some(s) = &cli.ssh {
        c.ssh_target = s.clone();
    }
    if !cfg.server.socket_path.is_empty() {
        c.socket_path = PathBuf::from(&cfg.server.socket_path);
    }
    AwayModeClient::new(c)
}

async fn run_daemon(cfg: Config) -> Result<()> {
    let display = create_display_backend(&cfg.display)?;
    let power: Arc<dyn PowerController> = Arc::new(PowerManager::new_default(cfg.power.clone())?);
    let sm = StateManager::new(display.clone(), power.clone(), Mode::NORMAL);

    #[cfg(unix)]
    let unix_srv = {
        let sock = if cfg.server.socket_path.is_empty() {
            default_socket_path()
        } else {
            PathBuf::from(&cfg.server.socket_path)
        };
        Some(UnixServerHandle::start(sock, Arc::clone(&sm)).await?)
    };
    let http_srv = HttpServerHandle::start(cfg.server.clone(), Arc::clone(&sm)).await?;

    let sm_get = Arc::clone(&sm);
    let sm_upd = Arc::clone(&sm);
    power.start_monitoring(
        Arc::new(move || sm_get.mode().as_str().to_string()),
        Arc::new(move || sm_upd.notify_telemetry()),
    );

    let rt_handle = tokio::runtime::Handle::current();
    let sm_fs = Arc::clone(&sm);
    let sm_wake = Arc::clone(&sm);
    let disp_wake = Arc::clone(&display);
    let mut failsafe = FailsafeMonitor::start(
        cfg.failsafe.clone(),
        Arc::new(move |reason| {
            let sm_c = Arc::clone(&sm_fs);
            let r = reason.to_string();
            rt_handle.spawn(async move {
                if let Err(err) = sm_c.set_mode(Mode::NORMAL, &r).await {
                    error!("Failed to transition to NORMAL on failsafe ({}): {}", r, err);
                }
            });
        }),
        Arc::new(move || {
            sm_wake.mode() == Mode::REMOTE
                && disp_wake.using_dpms_fallback()
                && disp_wake
                    .dpms_entered_at()
                    .map(|t| t.elapsed() > Duration::from_secs(2))
                    .unwrap_or(false)
        }),
    );

    let relay = RelayAgent::start(cfg.relay.url.clone(), Arc::clone(&sm), None);
    info!("Starting away-mode Rust daemon (initial mode: {})", sm.mode().as_str());

    #[cfg(unix)]
    {
        use tokio::signal::unix::{signal, SignalKind};
        let mut sigterm = signal(SignalKind::terminate())?;
        tokio::select! {
            _ = tokio::signal::ctrl_c() => info!("Received SIGINT"),
            _ = sigterm.recv() => info!("Received SIGTERM"),
        }
    }
    #[cfg(not(unix))]
    {
        let _ = tokio::signal::ctrl_c().await;
    }

    info!("Stopping away-mode daemon");
    if let Some(r) = relay {
        r.stop();
    }
    failsafe.stop();
    http_srv.stop();
    #[cfg(unix)]
    if let Some(u) = unix_srv {
        u.stop();
    }
    if sm.mode() == Mode::REMOTE {
        let _ = sm.set_mode(Mode::NORMAL, "daemon_shutdown").await;
    }
    power.cleanup().await;
    Ok(())
}

#[tokio::main]
async fn main() -> Result<()> {
    let filter = std::env::var("RUST_LOG").unwrap_or_else(|_| "info".into());
    tracing_subscriber::fmt()
        .with_env_filter(filter)
        .with_target(true)
        .init();

    let cli = Cli::parse();
    let cfg_path = cli.config.clone().unwrap_or_else(default_config_path);

    if let Commands::InitConfig = cli.command {
        if cfg_path.exists() {
            println!("Config already exists: {}", cfg_path.display());
            return Ok(());
        }
        let mut cfg = Config::default();
        use rand::RngCore;
        let mut bytes = [0u8; 32];
        rand::thread_rng().fill_bytes(&mut bytes);
        use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine as _};
        cfg.server.token = URL_SAFE_NO_PAD.encode(bytes);
        let saved = save_config(&cfg, Some(&cfg_path))?;
        println!("Created default config: {}", saved.display());
        return Ok(());
    }

    if let Commands::Mcp = cli.command {
        return mcp::run_mcp_stdio().await;
    }

    let cfg = load_config(Some(&cfg_path))?;

    match &cli.command {
        Commands::Daemon => run_daemon(cfg).await,
        Commands::On => {
            let res = build_client(&cli, &cfg).on().await?;
            println!("{}", serde_json::to_string_pretty(&res)?);
            Ok(())
        }
        Commands::Off => {
            let res = build_client(&cli, &cfg).off().await?;
            println!("{}", serde_json::to_string_pretty(&res)?);
            Ok(())
        }
        Commands::Toggle => {
            let res = build_client(&cli, &cfg).toggle().await?;
            println!("{}", serde_json::to_string_pretty(&res)?);
            Ok(())
        }
        Commands::Status => {
            let res = build_client(&cli, &cfg).status().await?;
            println!("{}", serde_json::to_string_pretty(&res)?);
            Ok(())
        }
        Commands::SetPowerProfile { profile } => {
            let res = build_client(&cli, &cfg).set_power_profile(profile).await?;
            println!("{}", serde_json::to_string_pretty(&res)?);
            Ok(())
        }
        Commands::Pair { relay } => {
            let relay_url = relay
                .as_deref()
                .unwrap_or(&cfg.relay.url)
                .trim()
                .to_string();
            if relay_url.is_empty() {
                eprintln!("Error: Relay URL is not configured. Pass --relay https://<worker>.workers.dev");
                std::process::exit(1);
            }
            let ident = load_or_create_identity(None)?;
            let res = request_pairing_code(&relay_url, &ident).await?;
            if let Some(pair_url) = res.get("pair_url").and_then(|v| v.as_str()) {
                if let Some(qr) = render_qr_terminal(pair_url) {
                    print!("{qr}");
                }
                println!("Pairing Code : {}  (valid for 5 minutes)", res["code"].as_str().unwrap_or(""));
                println!("Client URL   : {}", pair_url);
                println!("Device ID    : {}", ident.device_id);
            }
            Ok(())
        }
        Commands::Gui => {
            let url = format!("http://{}:{}/ui", cfg.server.host, cfg.server.port);
            println!("Opening local control UI: {url}");
            #[cfg(target_os = "linux")]
            let _ = Command::new("xdg-open").arg(&url).spawn();
            #[cfg(windows)]
            let _ = Command::new("cmd").args(["/C", "start", &url]).spawn();
            Ok(())
        }
        Commands::Uninstall { purge } => {
            let relay_base = if cfg.relay.url.trim().is_empty() {
                "https://away-mode-relay.outshinelee.workers.dev"
            } else {
                cfg.relay.url.trim().trim_end_matches('/')
            };
            #[cfg(unix)]
            {
                let script_url = format!("{relay_base}/uninstall.sh");
                let mut cmd = Command::new("bash");
                cmd.args(["-c", r#"curl -fsSL "$1" | bash -s -- "${@:2}""#, "--", &script_url]);
                if *purge {
                    cmd.arg("--purge");
                }
                let status = cmd.status()?;
                if !status.success() {
                    anyhow::bail!("Uninstall script failed with status: {status}");
                }
                Ok(())
            }
            #[cfg(windows)]
            {
                let script_url = format!("{relay_base}/uninstall.ps1");
                let ps_cmd = if *purge {
                    format!(
                        "& ([scriptblock]::Create((Invoke-RestMethod -Uri '{script_url}' -UseBasicParsing))) -Purge"
                    )
                } else {
                    format!(
                        "Invoke-RestMethod -Uri '{script_url}' -UseBasicParsing | Invoke-Expression"
                    )
                };
                let status = Command::new("powershell")
                    .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", &ps_cmd])
                    .status()?;
                if !status.success() {
                    anyhow::bail!("Uninstall script failed with status: {status}");
                }
                Ok(())
            }
        }
        Commands::InitConfig | Commands::Mcp => unreachable!(),
    }
}

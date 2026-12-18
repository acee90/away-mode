mod client;
mod config;
mod display;
mod failsafe;
mod fan;
mod mcp;
mod power;
mod relay;
mod server;
mod state;
mod tray;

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
use crate::tray::TrayHandle;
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
    /// Show current display, power telemetry, and savings summary
    Status,
    /// Show daily/weekly/monthly/quarterly power savings history
    History,
    /// Set REMOTE power profile (adaptive, power-saver, balanced, performance, none)
    SetPowerProfile { profile: String },
    /// Show live PC fan speeds and control capabilities
    Fans,
    /// Set PC fan mode/speed (e.g. away-mode set-fan amdgpu:1 manual 50 or auto)
    SetFan {
        fan_id: String,
        mode: String,
        percent: Option<u8>,
    },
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
    }
    if let Some(s) = &cli.ssh {
        c.ssh_target = s.clone();
    }
    AwayModeClient::new(c.with_config_fallback(cfg))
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
    let (exit_tx, mut exit_rx) = tokio::sync::watch::channel(false);
    let mut tray = TrayHandle::start(
        &cfg,
        &cfg.tray,
        Arc::clone(&sm),
        Arc::new(move || {
            let _ = exit_tx.send(true);
        }),
    );
    info!("Starting away-mode Rust daemon (initial mode: {})", sm.mode().as_str());

    let tray_exit = async {
        while !*exit_rx.borrow() {
            if exit_rx.changed().await.is_err() {
                break;
            }
        }
    };

    #[cfg(unix)]
    {
        use tokio::signal::unix::{signal, SignalKind};
        let mut sigterm = signal(SignalKind::terminate())?;
        tokio::select! {
            _ = tokio::signal::ctrl_c() => info!("Received SIGINT"),
            _ = sigterm.recv() => info!("Received SIGTERM"),
            _ = tray_exit => info!("Received exit request from system tray"),
        }
    }
    #[cfg(not(unix))]
    {
        tokio::select! {
            _ = tokio::signal::ctrl_c() => info!("Received Ctrl+C"),
            _ = tray_exit => info!("Received exit request from system tray"),
        }
    }

    info!("Stopping away-mode daemon");
    tray.stop();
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
        let cfg = load_config(Some(&cfg_path)).unwrap_or_default();
        return mcp::run_mcp_stdio(build_client(&cli, &cfg)).await;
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
            println!("{}", serde_json::to_string_pretty(&format_status_output(res))?);
            Ok(())
        }
        Commands::History => {
            let res = build_client(&cli, &cfg).status().await?;
            println!("{}", serde_json::to_string_pretty(&format_history_output(&res))?);
            Ok(())
        }
        Commands::SetPowerProfile { profile } => {
            let res = build_client(&cli, &cfg).set_power_profile(profile).await?;
            println!("{}", serde_json::to_string_pretty(&res)?);
            Ok(())
        }
        Commands::Fans => {
            let res = build_client(&cli, &cfg).status().await?;
            println!("{}", serde_json::to_string_pretty(&format_fans_output(&res))?);
            Ok(())
        }
        Commands::SetFan { fan_id, mode, percent } => {
            let res = build_client(&cli, &cfg).set_fan(fan_id, mode, *percent).await?;
            println!("{}", serde_json::to_string_pretty(&format_fans_output(&res))?);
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

fn format_status_output(mut val: serde_json::Value) -> serde_json::Value {
    if let Some(stats) = val
        .get_mut("power")
        .and_then(|p| p.get_mut("stats"))
        .and_then(|s| s.as_object_mut())
    {
        stats.remove("history");
    }
    val
}

fn format_history_output(val: &serde_json::Value) -> serde_json::Value {
    val.get("power")
        .and_then(|p| p.get("stats"))
        .and_then(|s| s.get("history"))
        .cloned()
        .unwrap_or_else(|| serde_json::json!({}))
}

fn format_fans_output(val: &serde_json::Value) -> serde_json::Value {
    let power = val.get("power");
    let mut out = serde_json::Map::new();
    out.insert(
        "fans".into(),
        power
            .and_then(|p| p.get("fans"))
            .cloned()
            .unwrap_or_else(|| serde_json::json!([])),
    );
    if let Some(limit) = power.and_then(|p| p.get("fan_failsafe_temp_c")) {
        out.insert("fan_failsafe_temp_c".into(), limit.clone());
    }
    if let Some(trig) = power.and_then(|p| p.get("fan_failsafe_triggered")) {
        out.insert("fan_failsafe_triggered".into(), trig.clone());
    }
    serde_json::Value::Object(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn status_and_history_outputs_are_separated() {
        let raw = json!({
            "mode": "NORMAL",
            "state": "off",
            "power": {
                "cpu_power_w": 18.5,
                "stats": {
                    "saved_wh": 12.0,
                    "history": {
                        "today": { "saved_wh": 12.0 },
                        "week": { "days": [{"day": "2026-12-02", "saved_wh": 12.0}] }
                    }
                }
            }
        });

        let st = format_status_output(raw.clone());
        assert_eq!(st["mode"], json!("NORMAL"));
        assert_eq!(st["power"]["stats"]["saved_wh"], json!(12.0));
        assert!(st["power"]["stats"].get("history").is_none());

        let hist = format_history_output(&raw);
        assert_eq!(hist["today"]["saved_wh"], json!(12.0));
        assert_eq!(hist["week"]["days"][0]["day"], json!("2026-12-02"));
    }

    #[test]
    fn fans_output_extracts_fans_and_failsafe() {
        let raw = json!({
            "mode": "NORMAL",
            "power": {
                "fans": [{"id": "amdgpu:1", "name": "GPU Fan", "rpm": 1200, "percent": 45, "mode": "manual"}],
                "fan_failsafe_temp_c": 85.0,
                "fan_failsafe_triggered": true
            }
        });
        let out = format_fans_output(&raw);
        assert_eq!(out["fans"][0]["id"], json!("amdgpu:1"));
        assert_eq!(out["fan_failsafe_temp_c"], json!(85.0));
        assert_eq!(out["fan_failsafe_triggered"], json!(true));
    }
}

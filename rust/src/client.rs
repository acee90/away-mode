use crate::config::default_socket_path;
#[cfg(unix)]
use crate::server::send_unix_command;
use anyhow::{anyhow, Result};
use serde_json::{json, Value};
use std::env;
use std::path::PathBuf;
use std::process::Command;
use std::time::Duration;

#[derive(Debug, Clone)]
pub struct ClientConfig {
    pub socket_path: PathBuf,
    pub url: String,
    pub token: String,
    pub ssh_target: String,
    pub timeout: Duration,
}

impl ClientConfig {
    pub fn from_env() -> Self {
        let sock = env::var("AWAY_MODE_SOCKET").unwrap_or_default().trim().to_string();
        Self {
            socket_path: if sock.is_empty() {
                default_socket_path()
            } else {
                PathBuf::from(sock)
            },
            url: env::var("AWAY_MODE_URL").unwrap_or_default().trim().to_string(),
            token: env::var("AWAY_MODE_TOKEN").unwrap_or_default().trim().to_string(),
            ssh_target: env::var("AWAY_MODE_SSH").unwrap_or_default().trim().to_string(),
            timeout: Duration::from_secs(5),
        }
    }
}

pub struct AwayModeClient {
    cfg: ClientConfig,
}

impl AwayModeClient {
    pub fn new(cfg: ClientConfig) -> Self {
        Self { cfg }
    }

    pub async fn status(&self) -> Result<Value> {
        self.execute("status", "").await
    }

    pub async fn on(&self) -> Result<Value> {
        self.execute("on", "").await
    }

    pub async fn off(&self) -> Result<Value> {
        self.execute("off", "").await
    }

    pub async fn toggle(&self) -> Result<Value> {
        self.execute("toggle", "").await
    }

    pub async fn set_power_profile(&self, profile: &str) -> Result<Value> {
        self.execute("set_power_profile", &profile.trim().to_lowercase()).await
    }

    async fn execute(&self, action: &str, profile: &str) -> Result<Value> {
        if !self.cfg.ssh_target.is_empty() {
            return self.via_ssh(action, profile);
        }
        if !self.cfg.url.is_empty() {
            return self.via_http(action, profile).await;
        }
        #[cfg(unix)]
        if self.cfg.socket_path.exists() {
            let res = send_unix_command(&self.cfg.socket_path, action, "client", profile).await?;
            if res.get("error").is_some() {
                return Err(anyhow!("Server error: {}", res));
            }
            return Ok(res);
        }
        Err(anyhow!(
            "Cannot reach away-mode daemon (no socket at {}, no AWAY_MODE_URL, no AWAY_MODE_SSH)",
            self.cfg.socket_path.display()
        ))
    }

    async fn via_http(&self, action: &str, profile: &str) -> Result<Value> {
        let base = self.cfg.url.trim_end_matches('/');
        let client = reqwest::Client::builder().timeout(self.cfg.timeout).build()?;

        let mut req = if action == "status" {
            client.get(format!("{base}/status"))
        } else if action == "set_power_profile" {
            client
                .post(format!("{base}/power_profile"))
                .json(&json!({ "profile": profile }))
        } else if !self.cfg.token.is_empty() && action != "toggle" {
            client.post(format!("{base}/webhook?state={action}"))
        } else {
            client.post(format!("{base}/state?state={action}"))
        };

        req = req.header("User-Agent", "away-mode-client/0.2.0");
        if !self.cfg.token.is_empty() {
            req = req.header("X-Token", &self.cfg.token);
        }

        let resp = req.send().await?;
        let status = resp.status();
        let text = resp.text().await?;
        if !status.is_success() {
            return Err(anyhow!("HTTP {}: {}", status, text));
        }
        Ok(serde_json::from_str(&text)?)
    }

    fn via_ssh(&self, action: &str, profile: &str) -> Result<Value> {
        let mut cmd = Command::new("ssh");
        cmd.arg(&self.cfg.ssh_target).arg("away-mode");
        if action == "set_power_profile" {
            cmd.arg("set-power-profile").arg(profile);
        } else {
            cmd.arg(action);
        }
        let out = cmd.output()?;
        if !out.status.success() {
            let err = String::from_utf8_lossy(&out.stderr);
            return Err(anyhow!("SSH command failed: {}", err.trim()));
        }
        let stdout = String::from_utf8_lossy(&out.stdout);
        Ok(serde_json::from_str(stdout.trim())?)
    }
}

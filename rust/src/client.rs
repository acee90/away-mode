use crate::config::{default_socket_path, Config};
#[cfg(unix)]
use crate::server::send_unix_payload;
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

    pub fn with_config_fallback(mut self, cfg: &Config) -> Self {
        if self.token.is_empty() && !cfg.server.token.is_empty() {
            self.token = cfg.server.token.clone();
        }
        if !cfg.server.socket_path.is_empty() {
            self.socket_path = PathBuf::from(&cfg.server.socket_path);
        }
        if self.url.is_empty()
            && self.ssh_target.is_empty()
            && cfg.server.port > 0
            && (cfg!(windows) || !self.socket_path.exists())
        {
            let host = match cfg.server.host.trim() {
                "" | "0.0.0.0" | "::" => "127.0.0.1",
                h => h,
            };
            self.url = format!("http://{}:{}", host, cfg.server.port);
        }
        self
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
        self.execute_simple("status").await
    }

    pub async fn on(&self) -> Result<Value> {
        self.execute_simple("on").await
    }

    pub async fn off(&self) -> Result<Value> {
        self.execute_simple("off").await
    }

    pub async fn toggle(&self) -> Result<Value> {
        self.execute_simple("toggle").await
    }

    pub async fn set_power_profile(&self, profile: &str) -> Result<Value> {
        self.execute(json!({
            "action": "set_power_profile",
            "profile": profile.trim().to_lowercase(),
        }))
        .await
    }

    pub async fn set_fan(&self, fan_id: &str, mode: &str, percent: Option<u8>) -> Result<Value> {
        let mut payload = json!({
            "action": "set_fan",
            "fan_id": fan_id.trim(),
            "mode": mode.trim().to_lowercase(),
        });
        if let Some(p) = percent {
            payload["percent"] = json!(p);
        }
        self.execute(payload).await
    }

    async fn execute_simple(&self, action: &str) -> Result<Value> {
        self.execute(json!({ "action": action })).await
    }

    async fn execute(&self, mut payload: Value) -> Result<Value> {
        if !self.cfg.ssh_target.is_empty() {
            return self.via_ssh(&payload);
        }
        if !self.cfg.url.is_empty() {
            return self.via_http(&payload).await;
        }
        #[cfg(unix)]
        if self.cfg.socket_path.exists() {
            if let Some(obj) = payload.as_object_mut() {
                obj.entry("reason").or_insert_with(|| json!("client"));
            }
            let res = send_unix_payload(&self.cfg.socket_path, &payload).await?;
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

    async fn via_http(&self, payload: &Value) -> Result<Value> {
        let action = payload.get("action").and_then(|v| v.as_str()).unwrap_or("");
        let base = self.cfg.url.trim_end_matches('/');
        let client = reqwest::Client::builder().timeout(self.cfg.timeout).build()?;

        let mut req = if action == "status" {
            client.get(format!("{base}/status"))
        } else if action == "set_power_profile" {
            let profile = payload.get("profile").and_then(|v| v.as_str()).unwrap_or("");
            client
                .post(format!("{base}/power_profile"))
                .json(&json!({ "profile": profile }))
        } else if action == "set_fan" {
            client.post(format!("{base}/fan")).json(payload)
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

    fn via_ssh(&self, payload: &Value) -> Result<Value> {
        let action = payload.get("action").and_then(|v| v.as_str()).unwrap_or("");
        let mut cmd = Command::new("ssh");
        cmd.arg(&self.cfg.ssh_target).arg("away-mode");
        if action == "set_power_profile" {
            let profile = payload.get("profile").and_then(|v| v.as_str()).unwrap_or("");
            cmd.arg("set-power-profile").arg(profile);
        } else if action == "set_fan" {
            let fan_id = payload.get("fan_id").and_then(|v| v.as_str()).unwrap_or("");
            let mode = payload.get("mode").and_then(|v| v.as_str()).unwrap_or("");
            cmd.arg("set-fan").arg(fan_id).arg(mode);
            if let Some(p) = payload.get("percent").and_then(|v| v.as_u64()) {
                cmd.arg(p.to_string());
            }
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn config_fallback_populates_http_url_and_token_when_socket_missing() {
        let mut cfg = Config::default();
        cfg.server.host = "0.0.0.0".into();
        cfg.server.port = 9876;
        cfg.server.token = "tok123".into();
        cfg.server.socket_path = "/tmp/nonexistent-away-mode-test.sock".into();

        let client_cfg = ClientConfig {
            socket_path: PathBuf::from("/tmp/nonexistent-away-mode-test.sock"),
            url: String::new(),
            token: String::new(),
            ssh_target: String::new(),
            timeout: Duration::from_secs(5),
        }
        .with_config_fallback(&cfg);

        assert_eq!(client_cfg.url, "http://127.0.0.1:9876");
        assert_eq!(client_cfg.token, "tok123");
    }

    #[test]
    fn config_fallback_preserves_explicit_url_or_ssh() {
        let mut cfg = Config::default();
        cfg.server.port = 9876;
        cfg.server.socket_path = "/tmp/nonexistent-away-mode-test.sock".into();

        let explicit_url = ClientConfig {
            socket_path: PathBuf::from("/tmp/nonexistent-away-mode-test.sock"),
            url: "http://100.64.0.2:8765".into(),
            token: String::new(),
            ssh_target: String::new(),
            timeout: Duration::from_secs(5),
        }
        .with_config_fallback(&cfg);
        assert_eq!(explicit_url.url, "http://100.64.0.2:8765");

        let explicit_ssh = ClientConfig {
            socket_path: PathBuf::from("/tmp/nonexistent-away-mode-test.sock"),
            url: String::new(),
            token: String::new(),
            ssh_target: "user@host".into(),
            timeout: Duration::from_secs(5),
        }
        .with_config_fallback(&cfg);
        assert_eq!(explicit_ssh.url, "");
    }
}

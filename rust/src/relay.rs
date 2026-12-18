use crate::config::default_device_path;
use crate::state::{Mode, StateManager};
use anyhow::{anyhow, Result};
use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine as _};
use futures_util::{SinkExt, StreamExt};
use qrcode::{Color, QrCode};
use rand::RngCore;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};
use tokio::sync::watch;
use tokio_tungstenite::tungstenite::Message;
use tracing::{error, info, warn};
use url::Url;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DeviceIdentity {
    pub device_id: String,
    pub device_secret: String,
}

pub fn load_or_create_identity(path: Option<&Path>) -> Result<DeviceIdentity> {
    let target = path.map(PathBuf::from).unwrap_or_else(default_device_path);
    if target.exists() {
        let raw = fs::read_to_string(&target)?;
        let ident: DeviceIdentity = serde_json::from_str(&raw)?;
        return Ok(ident);
    }
    if let Some(parent) = target.parent() {
        fs::create_dir_all(parent)?;
    }
    let mut id_bytes = [0u8; 12];
    let mut sec_bytes = [0u8; 32];
    rand::thread_rng().fill_bytes(&mut id_bytes);
    rand::thread_rng().fill_bytes(&mut sec_bytes);
    let ident = DeviceIdentity {
        device_id: hex::encode(id_bytes),
        device_secret: URL_SAFE_NO_PAD.encode(sec_bytes),
    };
    fs::write(&target, serde_json::to_string_pretty(&ident)?)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = fs::set_permissions(&target, fs::Permissions::from_mode(0o600));
    }
    Ok(ident)
}

pub async fn request_pairing_code(relay_url: &str, ident: &DeviceIdentity) -> Result<Value> {
    let url = format!("{}/api/pair/init", relay_url.trim_end_matches('/'));
    let hostname = gethostname::gethostname().to_string_lossy().trim().to_string();
    let mut body = json!({
        "device_id": ident.device_id,
        "device_secret": ident.device_secret,
    });
    if !hostname.is_empty() {
        body["device_name"] = json!(hostname);
    }
    let client = reqwest::Client::builder()
        .timeout(Duration::from_secs(10))
        .build()?;
    let resp = client
        .post(&url)
        .header("User-Agent", "away-mode/0.2.0")
        .json(&body)
        .send()
        .await?;
    if !resp.status().is_success() {
        let code = resp.status();
        let detail = resp.text().await.unwrap_or_default();
        return Err(anyhow!("Pairing init failed ({code}): {detail}"));
    }
    Ok(resp.json().await?)
}

pub fn render_qr_terminal(text: &str) -> Option<String> {
    let code = QrCode::new(text.as_bytes()).ok()?;
    let w = code.width();
    let border = 2usize;
    let total = w + border * 2;
    let is_dark = |x: usize, y: usize| -> bool {
        if x < border || y < border || x >= w + border || y >= w + border {
            false
        } else {
            code[(x - border, y - border)] == Color::Dark
        }
    };
    let mut out = String::new();
    let mut y = 0;
    while y < total {
        for x in 0..total {
            let top = is_dark(x, y);
            let bot = if y + 1 < total { is_dark(x, y + 1) } else { false };
            let ch = match (top, bot) {
                (true, true) => '█',
                (true, false) => '▀',
                (false, true) => '▄',
                (false, false) => ' ',
            };
            out.push(ch);
        }
        out.push('\n');
        y += 2;
    }
    Some(out)
}

pub struct RelayAgent {
    stop: watch::Sender<bool>,
}

impl RelayAgent {
    pub fn start(relay_url: String, sm: Arc<StateManager>, identity_path: Option<PathBuf>) -> Option<Self> {
        let trimmed = relay_url.trim().trim_end_matches('/').to_string();
        if trimmed.is_empty() {
            info!("Relay URL not configured; outbound relay disabled");
            return None;
        }
        let (stop, mut stop_rx) = watch::channel(false);
        let clients_count = Arc::new(AtomicUsize::new(0));

        info!("Outbound relay agent started ({})", trimmed);
        tokio::spawn(async move {
            let ident = match load_or_create_identity(identity_path.as_deref()) {
                Ok(i) => i,
                Err(err) => {
                    error!("Failed to load device identity: {err}");
                    return;
                }
            };
            let ws_url = match build_ws_url(&trimmed, &ident) {
                Ok(u) => u,
                Err(err) => {
                    error!("Invalid relay URL: {err}");
                    return;
                }
            };

            let mut backoff_sec = 2u64;
            while !*stop_rx.borrow() {
                match tokio_tungstenite::connect_async(&ws_url).await {
                    Ok((ws_stream, _)) => {
                        backoff_sec = 2;
                        info!("Connected to relay as device {}", ident.device_id);
                        let (mut write, mut read) = ws_stream.split();
                        let mut state_rx = sm.subscribe();
                        let mut telem_rx = sm.subscribe_telemetry();

                        let initial = json!({ "type": "state" });
                        let mut payload = sm.status();
                        if let Some(obj) = payload.as_object_mut() {
                            obj.insert("type".into(), initial["type"].clone());
                        }
                        let _ = write.send(Message::Text(payload.to_string().into())).await;

                        let mut last_push = Instant::now();
                        let mut ticker = tokio::time::interval(Duration::from_secs(10));
                        ticker.tick().await;

                        loop {
                            tokio::select! {
                                _ = stop_rx.changed() => {
                                    if *stop_rx.borrow() {
                                        let _ = write.send(Message::Close(None)).await;
                                        info!("Outbound relay agent stopped");
                                        return;
                                    }
                                }
                                Ok(_) = state_rx.recv() => {
                                    let mut st = sm.status();
                                    if let Some(obj) = st.as_object_mut() {
                                        obj.insert("type".into(), json!("state"));
                                    }
                                    if write.send(Message::Text(st.to_string().into())).await.is_err() {
                                        break;
                                    }
                                    last_push = Instant::now();
                                }
                                Ok(_) = telem_rx.recv() => {
                                    if clients_count.load(Ordering::Relaxed) > 0 {
                                        let mut st = sm.status();
                                        if let Some(obj) = st.as_object_mut() {
                                            obj.insert("type".into(), json!("state"));
                                        }
                                        if write.send(Message::Text(st.to_string().into())).await.is_err() {
                                            break;
                                        }
                                        last_push = Instant::now();
                                    }
                                }
                                _ = ticker.tick() => {
                                    if clients_count.load(Ordering::Relaxed) > 0 && last_push.elapsed() >= Duration::from_secs(10) {
                                        let mut st = sm.status();
                                        if let Some(obj) = st.as_object_mut() {
                                            obj.insert("type".into(), json!("state"));
                                        }
                                        if write.send(Message::Text(st.to_string().into())).await.is_err() {
                                            break;
                                        }
                                        last_push = Instant::now();
                                    } else if write.send(Message::Ping(b"ping".to_vec().into())).await.is_err() {
                                        break;
                                    }
                                }
                                msg_opt = read.next() => {
                                    match msg_opt {
                                        Some(Ok(Message::Text(text))) => {
                                            let send_state = handle_relay_message(&text, &sm, &clients_count).await;
                                            if send_state {
                                                let mut st = sm.status();
                                                if let Some(obj) = st.as_object_mut() {
                                                    obj.insert("type".into(), json!("state"));
                                                }
                                                let _ = write.send(Message::Text(st.to_string().into())).await;
                                                last_push = Instant::now();
                                            }
                                        }
                                        Some(Ok(Message::Ping(p))) => {
                                            let _ = write.send(Message::Pong(p)).await;
                                        }
                                        Some(Ok(Message::Close(_))) | None => break,
                                        Some(Err(_)) => break,
                                        _ => {}
                                    }
                                }
                            }
                        }
                        clients_count.store(0, Ordering::Relaxed);
                    }
                    Err(err) => {
                        warn!("Relay connection error: {} (retrying in {}s)", err, backoff_sec);
                    }
                }

                tokio::select! {
                    _ = tokio::time::sleep(Duration::from_secs(backoff_sec)) => {}
                    _ = stop_rx.changed() => {
                        if *stop_rx.borrow() { break; }
                    }
                }
                backoff_sec = (backoff_sec * 2).min(30);
            }
            info!("Outbound relay agent stopped");
        });

        Some(Self { stop })
    }

    pub fn stop(&self) {
        let _ = self.stop.send(true);
    }
}

fn build_ws_url(relay_url: &str, ident: &DeviceIdentity) -> Result<String> {
    let mut parsed = Url::parse(relay_url)?;
    let scheme = if parsed.scheme() == "https" || parsed.scheme() == "wss" {
        "wss"
    } else {
        "ws"
    };
    parsed.set_scheme(scheme).map_err(|_| anyhow!("Invalid scheme"))?;
    parsed.set_path("/ws/device");
    parsed
        .query_pairs_mut()
        .clear()
        .append_pair("device_id", &ident.device_id)
        .append_pair("secret", &ident.device_secret);
    Ok(parsed.to_string())
}

async fn handle_relay_message(text: &str, sm: &Arc<StateManager>, clients_count: &AtomicUsize) -> bool {
    let Ok(msg) = serde_json::from_str::<Value>(text) else {
        return false;
    };
    let msg_type = msg.get("type").and_then(|v| v.as_str()).unwrap_or("");
    if msg_type == "clients" {
        let count = msg.get("count").and_then(|v| v.as_u64()).unwrap_or(0) as usize;
        clients_count.store(count, Ordering::Relaxed);
        return false;
    }
    if msg_type != "command" {
        return false;
    }
    let action = msg.get("action").and_then(|v| v.as_str()).unwrap_or("").to_lowercase();
    match action.as_str() {
        "on" => {
            if let Err(err) = sm.set_mode(Mode::REMOTE, "relay").await {
                error!("Failed relay 'on': {err}");
                return true;
            }
            false
        }
        "off" => {
            if let Err(err) = sm.set_mode(Mode::NORMAL, "relay").await {
                error!("Failed relay 'off': {err}");
                return true;
            }
            false
        }
        "toggle" => {
            if let Err(err) = sm.toggle("relay").await {
                error!("Failed relay 'toggle': {err}");
                return true;
            }
            false
        }
        "status" => true,
        "set_power_profile" => {
            let prof = msg.get("profile").and_then(|v| v.as_str()).unwrap_or("");
            if !prof.is_empty() {
                if let Err(err) = sm.set_power_profile(prof, "relay") {
                    error!("Failed relay 'set_power_profile': {err}");
                }
            }
            true
        }
        "set_fan" => {
            let fan_id = msg.get("fan_id").and_then(|v| v.as_str()).unwrap_or("");
            let mode = msg.get("mode").and_then(|v| v.as_str()).unwrap_or("");
            let percent = msg
                .get("percent")
                .and_then(|v| v.as_u64())
                .and_then(|v| u8::try_from(v).ok());
            if let Err(err) = sm.set_fan(fan_id, mode, percent, "relay") {
                error!("Failed relay 'set_fan': {err}");
            }
            true
        }
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::display::MockDisplayBackend;
    use crate::power::MockPowerManager;
    use std::env;

    #[test]
    fn identity_persistence_and_qr_render() {
        let dir = env::temp_dir().join(format!("away_mode_rust_ident_{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        let p = dir.join("device.json");
        let i1 = load_or_create_identity(Some(&p)).unwrap();
        let i2 = load_or_create_identity(Some(&p)).unwrap();
        assert_eq!(i1, i2);
        assert!(i1.device_id.len() >= 24);
        assert!(i1.device_secret.len() >= 32);

        let qr = render_qr_terminal("https://away-mode-relay.example.workers.dev/pair#tok123").unwrap();
        assert!(qr.contains('█') || qr.contains('▀') || qr.contains('▄'));
        let _ = fs::remove_dir_all(&dir);
    }

    #[tokio::test]
    async fn relay_message_dispatches_commands() {
        let disp = Arc::new(MockDisplayBackend::default());
        let pwr = Arc::new(MockPowerManager::default());
        let sm = StateManager::new(disp, pwr, Mode::NORMAL);
        let clients = AtomicUsize::new(0);

        handle_relay_message(r#"{"type":"command","action":"on"}"#, &sm, &clients).await;
        assert_eq!(sm.mode(), Mode::REMOTE);

        handle_relay_message(r#"{"type":"command","action":"set_power_profile","profile":"power-saver"}"#, &sm, &clients).await;
        assert_eq!(sm.status()["power"]["profile_mode"], "power-saver");

        handle_relay_message(r#"{"type":"command","action":"set_fan","fan_id":"amdgpu:1","mode":"manual","percent":55}"#, &sm, &clients).await;
        assert_eq!(sm.status()["power"]["fans"][0]["mode"], "manual");
        assert_eq!(sm.status()["power"]["fans"][0]["percent"], 55);

        handle_relay_message(r#"{"type":"command","action":"set_fan","fan_id":"amdgpu:1","mode":"auto"}"#, &sm, &clients).await;
        assert_eq!(sm.status()["power"]["fans"][0]["mode"], "auto");

        handle_relay_message(r#"{"type":"command","action":"off"}"#, &sm, &clients).await;
        assert_eq!(sm.mode(), Mode::NORMAL);

        handle_relay_message(r#"{"type":"clients","count":3}"#, &sm, &clients).await;
        assert_eq!(clients.load(Ordering::Relaxed), 3);
    }
}

use crate::display::DisplayBackend;
use crate::power::PowerController;
use anyhow::Result;
use chrono::Utc;
use serde::Serialize;
use serde_json::{json, Value};
use std::sync::{Arc, Mutex as StdMutex};
use tokio::sync::{broadcast, Mutex};
use tracing::{debug, info};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "UPPERCASE")]
pub enum Mode {
    NORMAL,
    REMOTE,
}

impl Mode {
    pub fn as_str(&self) -> &'static str {
        match self {
            Mode::NORMAL => "NORMAL",
            Mode::REMOTE => "REMOTE",
        }
    }
}

#[derive(Debug, Clone, Serialize)]
pub struct TransitionResult {
    pub previous: Mode,
    pub current: Mode,
    pub changed: bool,
    pub reason: String,
    pub timestamp: String,
}

#[derive(Debug, Clone)]
struct InnerState {
    mode: Mode,
    last_reason: String,
    last_changed_at: String,
}

pub struct StateManager {
    display: Arc<dyn DisplayBackend>,
    power: Arc<dyn PowerController>,
    transition_lock: Mutex<()>,
    inner: StdMutex<InnerState>,
    state_tx: broadcast::Sender<TransitionResult>,
    telemetry_tx: broadcast::Sender<()>,
}

impl StateManager {
    pub fn new(
        display: Arc<dyn DisplayBackend>,
        power: Arc<dyn PowerController>,
        initial_mode: Mode,
    ) -> Arc<Self> {
        let (state_tx, _) = broadcast::channel(32);
        let (telemetry_tx, _) = broadcast::channel(32);
        Arc::new(Self {
            display,
            power,
            transition_lock: Mutex::new(()),
            inner: StdMutex::new(InnerState {
                mode: initial_mode,
                last_reason: "boot_init".into(),
                last_changed_at: Utc::now().to_rfc3339(),
            }),
            state_tx,
            telemetry_tx,
        })
    }

    pub fn mode(&self) -> Mode {
        self.inner.lock().unwrap().mode
    }

    pub fn subscribe(&self) -> broadcast::Receiver<TransitionResult> {
        self.state_tx.subscribe()
    }

    pub fn subscribe_telemetry(&self) -> broadcast::Receiver<()> {
        self.telemetry_tx.subscribe()
    }

    pub fn notify_telemetry(&self) {
        let _ = self.telemetry_tx.send(());
    }

    pub fn status(&self) -> Value {
        let (mode, last_reason, last_changed_at) = {
            let st = self.inner.lock().unwrap();
            (st.mode, st.last_reason.clone(), st.last_changed_at.clone())
        };
        let mut payload = json!({
            "mode": mode.as_str(),
            "state": if mode == Mode::REMOTE { "on" } else { "off" },
            "last_reason": last_reason,
            "last_changed_at": last_changed_at,
        });
        let pwr = self.power.telemetry();
        if let Some(obj) = pwr.as_object() {
            if !obj.is_empty() {
                payload["power"] = pwr;
            }
        }
        payload
    }

    pub async fn set_mode(&self, target: Mode, reason: &str) -> Result<TransitionResult> {
        let _guard = self.transition_lock.lock().await;
        let prev = self.mode();
        if prev == target {
            let ts = self.inner.lock().unwrap().last_changed_at.clone();
            debug!("Idempotent no-op: already in {} (reason={})", target.as_str(), reason);
            return Ok(TransitionResult {
                previous: prev,
                current: prev,
                changed: false,
                reason: reason.to_string(),
                timestamp: ts,
            });
        }

        info!("Transitioning {} -> {} (reason={})", prev.as_str(), target.as_str(), reason);
        if target == Mode::REMOTE {
            self.power.enter_remote().await?;
            self.display.enter_remote().await?;
        } else {
            self.display.enter_normal().await?;
            self.power.enter_normal().await?;
        }

        let ts = Utc::now().to_rfc3339();
        {
            let mut st = self.inner.lock().unwrap();
            st.mode = target;
            st.last_reason = reason.to_string();
            st.last_changed_at = ts.clone();
        }
        let res = TransitionResult {
            previous: prev,
            current: target,
            changed: true,
            reason: reason.to_string(),
            timestamp: ts,
        };
        let _ = self.state_tx.send(res.clone());
        Ok(res)
    }

    pub async fn toggle(&self, reason: &str) -> Result<TransitionResult> {
        let target = match self.mode() {
            Mode::NORMAL => Mode::REMOTE,
            Mode::REMOTE => Mode::NORMAL,
        };
        self.set_mode(target, reason).await
    }

    pub fn set_power_profile(&self, profile_mode: &str, reason: &str) -> Result<Value> {
        let is_remote = self.mode() == Mode::REMOTE;
        self.power.set_power_profile_mode(profile_mode, is_remote)?;
        info!("Power profile mode set to '{}' (reason={})", profile_mode, reason);
        self.notify_telemetry();
        Ok(self.status())
    }

    pub fn set_fan(&self, fan_id: &str, mode: &str, percent: Option<u8>, reason: &str) -> Result<Value> {
        self.power.set_fan(fan_id, mode, percent)?;
        info!(
            "Fan '{}' set to '{}' (percent={:?}, reason={})",
            fan_id, mode, percent, reason
        );
        self.notify_telemetry();
        Ok(self.status())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::display::MockDisplayBackend;
    use crate::power::MockPowerManager;

    #[tokio::test]
    async fn state_transitions_are_idempotent_and_update_power_profile() {
        let disp = Arc::new(MockDisplayBackend::default());
        let pwr = Arc::new(MockPowerManager::default());
        let sm = StateManager::new(disp.clone(), pwr.clone(), Mode::NORMAL);

        let r0 = sm.set_mode(Mode::NORMAL, "init").await.unwrap();
        assert!(!r0.changed);

        let r1 = sm.set_mode(Mode::REMOTE, "client").await.unwrap();
        assert!(r1.changed);
        assert_eq!(r1.current, Mode::REMOTE);
        assert!(*pwr.inhibited.lock().unwrap());

        let st = sm.set_power_profile("power-saver", "test").unwrap();
        assert_eq!(st["power"]["profile_mode"], "power-saver");

        let st_fan = sm.set_fan("amdgpu:1", "manual", Some(60), "test").unwrap();
        assert_eq!(st_fan["power"]["fans"][0]["mode"], "manual");
        assert_eq!(st_fan["power"]["fans"][0]["percent"], 60);

        let r2 = sm.toggle("toggle").await.unwrap();
        assert_eq!(r2.current, Mode::NORMAL);
        assert!(!*pwr.inhibited.lock().unwrap());
    }
}

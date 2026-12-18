use anyhow::{anyhow, Result};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeSet, HashMap};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use tracing::{info, warn};

const GPU_DRIVERS: [&str; 3] = ["amdgpu", "radeon", "nouveau"];

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct FanInfo {
    pub id: String,
    pub name: String,
    pub driver: String,
    pub channel: u32,
    pub rpm: Option<u32>,
    pub min_rpm: Option<u32>,
    pub max_rpm: Option<u32>,
    pub percent: Option<u8>,
    pub mode: String, // "auto" | "manual" | "full" | "readonly"
    pub pwm_enable: Option<u8>,
    pub controllable: bool,
    pub writable: bool,
}

#[derive(Debug, Clone)]
struct FanChannel {
    info: FanInfo,
    pwm_path: PathBuf,
    pwm_enable_path: PathBuf,
    pwm_min: u32,
    pwm_max: u32,
}

#[derive(Default)]
struct FanOverrideState {
    saved_pwm_enable: HashMap<String, u8>,
    failsafe_triggered: bool,
}

pub fn pwm_to_percent(pwm: u32, pwm_min: u32, pwm_max: u32) -> u8 {
    if pwm_max <= pwm_min {
        return 0;
    }
    let clamped = pwm.clamp(pwm_min, pwm_max);
    let ratio = (clamped - pwm_min) as f64 / (pwm_max - pwm_min) as f64;
    (ratio * 100.0).round().clamp(0.0, 100.0) as u8
}

pub fn percent_to_pwm(percent: u8, pwm_min: u32, pwm_max: u32) -> u32 {
    if pwm_max <= pwm_min {
        return pwm_min;
    }
    let pct = percent.min(100) as f64 / 100.0;
    let val = pwm_min as f64 + pct * (pwm_max - pwm_min) as f64;
    (val.round() as u32).clamp(pwm_min, pwm_max)
}

fn read_u32(path: &Path) -> Option<u32> {
    fs::read_to_string(path).ok()?.trim().parse::<u32>().ok()
}

fn read_trimmed(path: &Path) -> Option<String> {
    let text = fs::read_to_string(path).ok()?;
    let trimmed = text.trim();
    if trimmed.is_empty() {
        None
    } else {
        Some(trimmed.to_string())
    }
}

#[cfg(target_os = "linux")]
fn is_path_writable(path: &Path) -> bool {
    use std::os::unix::ffi::OsStrExt;
    let Ok(c_path) = std::ffi::CString::new(path.as_os_str().as_bytes()) else {
        return false;
    };
    unsafe { libc::access(c_path.as_ptr(), libc::W_OK) == 0 }
}

#[cfg(not(target_os = "linux"))]
fn is_path_writable(path: &Path) -> bool {
    fs::metadata(path)
        .map(|m| !m.permissions().readonly())
        .unwrap_or(false)
}

fn parse_hwmon_index(name: &str) -> (u8, u32, String) {
    if let Some(rest) = name.strip_prefix("hwmon") {
        if let Ok(idx) = rest.parse::<u32>() {
            return (0, idx, name.to_string());
        }
    }
    (1, u32::MAX, name.to_string())
}

fn parse_fan_input_channel(file_name: &str) -> Option<u32> {
    let rest = file_name.strip_prefix("fan")?.strip_suffix("_input")?;
    if rest.is_empty() || !rest.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    rest.parse::<u32>().ok()
}

fn parse_pwm_channel(file_name: &str) -> Option<u32> {
    let rest = file_name.strip_prefix("pwm")?;
    if rest.is_empty() || !rest.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    rest.parse::<u32>().ok()
}

fn discover_fans(hwmon_root: &Path) -> Vec<FanChannel> {
    let Ok(entries) = fs::read_dir(hwmon_root) else {
        return Vec::new();
    };
    let mut dirs: Vec<PathBuf> = entries
        .filter_map(|e| e.ok().map(|e| e.path()))
        .filter(|p| p.is_dir())
        .collect();
    dirs.sort_by_key(|p| {
        let name = p
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or_default();
        parse_hwmon_index(name)
    });

    let mut driver_counts: HashMap<String, usize> = HashMap::new();
    let mut channels_out = Vec::new();

    for dir in dirs {
        let Some(driver_raw) = read_trimmed(&dir.join("name")) else {
            continue;
        };
        let driver = driver_raw.to_lowercase();
        let count = driver_counts.entry(driver.clone()).or_insert(0);
        *count += 1;
        let prefix = if *count == 1 {
            driver.clone()
        } else {
            format!("{driver}-{}", *count)
        };

        let Ok(file_entries) = fs::read_dir(&dir) else {
            continue;
        };
        let mut indices = BTreeSet::new();
        for fe in file_entries.flatten() {
            let fname = fe.file_name();
            let Some(s) = fname.to_str() else {
                continue;
            };
            if let Some(ch) = parse_fan_input_channel(s).or_else(|| parse_pwm_channel(s)) {
                indices.insert(ch);
            }
        }

        struct RawChannel {
            channel: u32,
            rpm: Option<u32>,
            min_rpm: Option<u32>,
            max_rpm: Option<u32>,
            label: Option<String>,
            has_pwm: bool,
            has_pwm_enable: bool,
            pwm_min: u32,
            pwm_max: u32,
            percent: Option<u8>,
            pwm_enable: Option<u8>,
            pwm_path: PathBuf,
            pwm_enable_path: PathBuf,
        }

        let mut raw_list = Vec::new();
        for ch in indices {
            let rpm = read_u32(&dir.join(format!("fan{ch}_input")));
            let min_rpm = read_u32(&dir.join(format!("fan{ch}_min")));
            let max_rpm = read_u32(&dir.join(format!("fan{ch}_max")));
            let label = read_trimmed(&dir.join(format!("fan{ch}_label")));

            let pwm_path = dir.join(format!("pwm{ch}"));
            let pwm_enable_path = dir.join(format!("pwm{ch}_enable"));
            let has_pwm = pwm_path.exists();
            let has_pwm_enable = pwm_enable_path.exists();

            // Filter out unused motherboard headers, while keeping Zero-RPM PWM fans (e.g. amdgpu).
            if !has_pwm
                && rpm.unwrap_or(0) == 0
                && label.is_none()
                && max_rpm.unwrap_or(0) == 0
            {
                continue;
            }

            let pwm_min = read_u32(&dir.join(format!("pwm{ch}_min"))).unwrap_or(0);
            let pwm_max = read_u32(&dir.join(format!("pwm{ch}_max")))
                .filter(|&v| v > pwm_min)
                .unwrap_or(255);
            let percent = if has_pwm {
                read_u32(&pwm_path).map(|v| pwm_to_percent(v, pwm_min, pwm_max))
            } else {
                None
            };
            let pwm_enable = if has_pwm_enable {
                read_u32(&pwm_enable_path).and_then(|v| u8::try_from(v).ok())
            } else {
                None
            };

            raw_list.push(RawChannel {
                channel: ch,
                rpm,
                min_rpm,
                max_rpm,
                label,
                has_pwm,
                has_pwm_enable,
                pwm_min,
                pwm_max,
                percent,
                pwm_enable,
                pwm_path,
                pwm_enable_path,
            });
        }

        let device_fan_count = raw_list.len();
        let is_gpu = GPU_DRIVERS.contains(&driver.as_str());

        for r in raw_list {
            let mode = if !r.has_pwm {
                "readonly"
            } else {
                match r.pwm_enable {
                    Some(1) => "manual",
                    Some(0) => "full",
                    Some(_) => "auto",
                    None => "readonly",
                }
            }
            .to_string();

            let controllable = r.has_pwm && r.has_pwm_enable;
            let writable = controllable
                && is_path_writable(&r.pwm_path)
                && is_path_writable(&r.pwm_enable_path);

            let name = if let Some(lbl) = r.label {
                lbl
            } else if is_gpu {
                if device_fan_count == 1 {
                    "GPU Fan".to_string()
                } else {
                    format!("GPU Fan {}", r.channel)
                }
            } else {
                format!("{driver} Fan {}", r.channel)
            };

            channels_out.push(FanChannel {
                info: FanInfo {
                    id: format!("{prefix}:{}", r.channel),
                    name,
                    driver: driver.clone(),
                    channel: r.channel,
                    rpm: r.rpm,
                    min_rpm: r.min_rpm,
                    max_rpm: r.max_rpm,
                    percent: r.percent,
                    mode,
                    pwm_enable: r.pwm_enable,
                    controllable,
                    writable,
                },
                pwm_path: r.pwm_path,
                pwm_enable_path: r.pwm_enable_path,
                pwm_min: r.pwm_min,
                pwm_max: r.pwm_max,
            });
        }
    }

    channels_out
}

pub struct FanManager {
    hwmon_root: PathBuf,
    failsafe_temp_c: f64,
    restore_auto_on_exit: bool,
    state: Mutex<FanOverrideState>,
}

impl FanManager {
    pub fn new(hwmon_root: PathBuf, failsafe_temp_c: f64, restore_auto_on_exit: bool) -> Self {
        Self {
            hwmon_root,
            failsafe_temp_c,
            restore_auto_on_exit,
            state: Mutex::new(FanOverrideState::default()),
        }
    }

    pub fn list_fans(&self) -> Vec<FanInfo> {
        discover_fans(&self.hwmon_root)
            .into_iter()
            .map(|c| c.info)
            .collect()
    }

    pub fn failsafe_temp_c(&self) -> f64 {
        self.failsafe_temp_c
    }

    pub fn failsafe_triggered(&self) -> bool {
        self.state.lock().unwrap().failsafe_triggered
    }

    pub fn set_fan(&self, fan_id: &str, mode: &str, percent: Option<u8>) -> Result<Vec<FanInfo>> {
        let id_trimmed = fan_id.trim();
        if id_trimmed.is_empty() {
            return Err(anyhow!("fan_id cannot be empty"));
        }
        let mode_norm = mode.trim().to_lowercase();
        if mode_norm != "auto" && mode_norm != "manual" {
            return Err(anyhow!("Unsupported fan mode '{mode}'; expected 'auto' or 'manual'"));
        }
        if mode_norm == "manual" {
            match percent {
                Some(p) if p <= 100 => {}
                Some(p) => return Err(anyhow!("Fan percent must be 0..=100 (got {p})")),
                None => return Err(anyhow!("percent (0..=100) is required when mode is 'manual'")),
            }
        }

        let channels = discover_fans(&self.hwmon_root);
        let targets: Vec<FanChannel> = if id_trimmed.eq_ignore_ascii_case("all") {
            let controllable: Vec<FanChannel> =
                channels.into_iter().filter(|c| c.info.controllable).collect();
            if controllable.is_empty() {
                return Err(anyhow!("No controllable PWM fans found"));
            }
            let writable: Vec<FanChannel> =
                controllable.into_iter().filter(|c| c.info.writable).collect();
            if writable.is_empty() {
                return Err(anyhow!(
                    "No writable PWM fans (install /etc/udev/rules.d/99-away-mode-hwmon.rules or run install.sh)"
                ));
            }
            writable
        } else {
            let Some(found) = channels.into_iter().find(|c| c.info.id == id_trimmed) else {
                return Err(anyhow!("Fan '{id_trimmed}' not found"));
            };
            if !found.info.controllable {
                return Err(anyhow!("Fan '{}' is read-only (no pwm/pwm_enable)", found.info.id));
            }
            if !found.info.writable {
                return Err(anyhow!(
                    "Permission denied for fan '{}' (install /etc/udev/rules.d/99-away-mode-hwmon.rules and join 'input' group)",
                    found.info.id
                ));
            }
            vec![found]
        };

        if mode_norm == "manual" {
            let pct = percent.unwrap();
            let mut st = self.state.lock().unwrap();
            st.failsafe_triggered = false;
            for ch in &targets {
                let orig = ch.info.pwm_enable.filter(|&v| v != 1).unwrap_or(2);
                st.saved_pwm_enable.entry(ch.info.id.clone()).or_insert(orig);
                // Write pwmN_enable=1 BEFORE writing pwmN so the kernel accepts manual PWM writes.
                fs::write(&ch.pwm_enable_path, "1").map_err(|e| {
                    anyhow!(
                        "Failed to enable manual mode on {}: {e}",
                        ch.pwm_enable_path.display()
                    )
                })?;
                let pwm_val = percent_to_pwm(pct, ch.pwm_min, ch.pwm_max);
                fs::write(&ch.pwm_path, pwm_val.to_string()).map_err(|e| {
                    anyhow!("Failed to set PWM on {}: {e}", ch.pwm_path.display())
                })?;
                info!("Set fan {} manual {}% (pwm={})", ch.info.id, pct, pwm_val);
            }
        } else {
            let mut st = self.state.lock().unwrap();
            st.failsafe_triggered = false;
            for ch in &targets {
                let restore_val = st.saved_pwm_enable.remove(&ch.info.id).unwrap_or(2);
                fs::write(&ch.pwm_enable_path, restore_val.to_string()).map_err(|e| {
                    anyhow!(
                        "Failed to restore auto mode on {}: {e}",
                        ch.pwm_enable_path.display()
                    )
                })?;
                info!("Restored fan {} to auto (pwm_enable={})", ch.info.id, restore_val);
            }
        }

        Ok(self.list_fans())
    }

    pub fn check_thermal_failsafe(&self, max_temp_c: Option<f64>) -> bool {
        if self.failsafe_temp_c <= 0.0 {
            return false;
        }
        let Some(temp) = max_temp_c else {
            return false;
        };
        if temp < self.failsafe_temp_c {
            return false;
        }

        let saved: HashMap<String, u8> = {
            let mut st = self.state.lock().unwrap();
            if st.saved_pwm_enable.is_empty() {
                return false;
            }
            st.failsafe_triggered = true;
            std::mem::take(&mut st.saved_pwm_enable)
        };

        let channels = discover_fans(&self.hwmon_root);
        for ch in channels {
            if let Some(restore_val) = saved.get(&ch.info.id) {
                if let Err(e) = fs::write(&ch.pwm_enable_path, restore_val.to_string()) {
                    warn!(
                        "Thermal failsafe failed to restore {} ({}): {e}",
                        ch.info.id,
                        ch.pwm_enable_path.display()
                    );
                }
            }
        }
        warn!(
            "Thermal failsafe triggered at {:.1}°C (limit {:.1}°C); restored manual fans to auto",
            temp, self.failsafe_temp_c
        );
        true
    }

    pub fn restore_all_auto(&self) {
        if !self.restore_auto_on_exit {
            return;
        }
        let saved: HashMap<String, u8> = {
            let mut st = self.state.lock().unwrap();
            std::mem::take(&mut st.saved_pwm_enable)
        };
        if saved.is_empty() {
            return;
        }
        let channels = discover_fans(&self.hwmon_root);
        for ch in channels {
            if let Some(restore_val) = saved.get(&ch.info.id) {
                if let Err(e) = fs::write(&ch.pwm_enable_path, restore_val.to_string()) {
                    warn!(
                        "Exit restore failed for fan {} ({}): {e}",
                        ch.info.id,
                        ch.pwm_enable_path.display()
                    );
                } else {
                    info!("Restored fan {} to auto on exit", ch.info.id);
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::env;
    use std::sync::atomic::{AtomicUsize, Ordering};

    static TEST_SEQ: AtomicUsize = AtomicUsize::new(0);

    fn make_temp_hwmon(tag: &str) -> PathBuf {
        let id = TEST_SEQ.fetch_add(1, Ordering::Relaxed);
        let dir = env::temp_dir().join(format!("away_mode_fan_{tag}_{}_{id}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn pwm_percent_roundtrip() {
        assert_eq!(pwm_to_percent(0, 0, 255), 0);
        assert_eq!(pwm_to_percent(128, 0, 255), 50);
        assert_eq!(pwm_to_percent(255, 0, 255), 100);
        assert_eq!(pwm_to_percent(500, 0, 255), 100);
        assert_eq!(pwm_to_percent(10, 20, 20), 0);

        assert_eq!(percent_to_pwm(0, 0, 255), 0);
        assert_eq!(percent_to_pwm(50, 0, 255), 128);
        assert_eq!(percent_to_pwm(100, 0, 255), 255);
        assert_eq!(percent_to_pwm(150, 0, 255), 255);
        assert_eq!(percent_to_pwm(50, 55, 255), 155);
    }

    #[test]
    fn discover_and_control_fake_hwmon_fans() {
        let root = make_temp_hwmon("ctrl");

        // hwmon0: amdgpu Zero-RPM fan (rpm=0, has pwm1 & pwm1_enable)
        let h0 = root.join("hwmon0");
        fs::create_dir_all(&h0).unwrap();
        fs::write(h0.join("name"), "amdgpu\n").unwrap();
        fs::write(h0.join("fan1_input"), "0\n").unwrap();
        fs::write(h0.join("fan1_min"), "0\n").unwrap();
        fs::write(h0.join("fan1_max"), "3300\n").unwrap();
        fs::write(h0.join("pwm1"), "0\n").unwrap();
        fs::write(h0.join("pwm1_enable"), "2\n").unwrap();
        fs::write(h0.join("pwm1_min"), "0\n").unwrap();
        fs::write(h0.join("pwm1_max"), "255\n").unwrap();

        // hwmon1: nct6775 with 1 active fan, 1 unused header (no pwm2, rpm=0), and 1 read-only tach
        let h1 = root.join("hwmon1");
        fs::create_dir_all(&h1).unwrap();
        fs::write(h1.join("name"), "nct6775\n").unwrap();
        fs::write(h1.join("fan1_input"), "1150\n").unwrap();
        fs::write(h1.join("fan1_label"), "CPU Fan\n").unwrap();
        fs::write(h1.join("pwm1"), "102\n").unwrap();
        fs::write(h1.join("pwm1_enable"), "2\n").unwrap();
        // unused header fan2
        fs::write(h1.join("fan2_input"), "0\n").unwrap();
        // read-only fan3
        fs::write(h1.join("fan3_input"), "900\n").unwrap();

        let mgr = FanManager::new(root.clone(), 85.0, true);
        let fans = mgr.list_fans();
        assert_eq!(fans.len(), 3);

        assert_eq!(fans[0].id, "amdgpu:1");
        assert_eq!(fans[0].name, "GPU Fan");
        assert_eq!(fans[0].rpm, Some(0));
        assert_eq!(fans[0].mode, "auto");
        assert!(fans[0].controllable);
        assert!(fans[0].writable);

        assert_eq!(fans[1].id, "nct6775:1");
        assert_eq!(fans[1].name, "CPU Fan");
        assert_eq!(fans[1].percent, Some(40));

        assert_eq!(fans[2].id, "nct6775:3");
        assert_eq!(fans[2].mode, "readonly");
        assert!(!fans[2].controllable);

        // Set single fan to manual 50%
        let updated = mgr.set_fan("amdgpu:1", "manual", Some(50)).unwrap();
        assert_eq!(fs::read_to_string(h0.join("pwm1_enable")).unwrap().trim(), "1");
        assert_eq!(fs::read_to_string(h0.join("pwm1")).unwrap().trim(), "128");
        assert_eq!(updated[0].mode, "manual");
        assert_eq!(updated[0].percent, Some(50));

        // Restore single fan to auto
        let restored = mgr.set_fan("amdgpu:1", "auto", None).unwrap();
        assert_eq!(fs::read_to_string(h0.join("pwm1_enable")).unwrap().trim(), "2");
        assert_eq!(restored[0].mode, "auto");

        // Set "all" controllable fans to manual 75%
        let all_manual = mgr.set_fan("all", "manual", Some(75)).unwrap();
        assert_eq!(all_manual[0].mode, "manual");
        assert_eq!(all_manual[0].percent, Some(75));
        assert_eq!(all_manual[1].mode, "manual");
        assert_eq!(all_manual[1].percent, Some(75));
        assert_eq!(all_manual[2].mode, "readonly");

        // Restore "all"
        let all_auto = mgr.set_fan("all", "auto", None).unwrap();
        assert_eq!(all_auto[0].mode, "auto");
        assert_eq!(all_auto[1].mode, "auto");

        // Invalid targets/inputs
        assert!(mgr.set_fan("nct6775:3", "manual", Some(50)).is_err());
        assert!(mgr.set_fan("missing:1", "auto", None).is_err());
        assert!(mgr.set_fan("amdgpu:1", "manual", None).is_err());

        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn thermal_failsafe_and_exit_restore() {
        let root = make_temp_hwmon("failsafe");
        let h0 = root.join("hwmon0");
        fs::create_dir_all(&h0).unwrap();
        fs::write(h0.join("name"), "amdgpu\n").unwrap();
        fs::write(h0.join("fan1_input"), "800\n").unwrap();
        fs::write(h0.join("pwm1"), "100\n").unwrap();
        fs::write(h0.join("pwm1_enable"), "2\n").unwrap();

        let mgr = FanManager::new(root.clone(), 85.0, true);
        mgr.set_fan("amdgpu:1", "manual", Some(30)).unwrap();
        assert!(!mgr.check_thermal_failsafe(Some(70.0)));
        assert!(!mgr.failsafe_triggered());
        assert_eq!(fs::read_to_string(h0.join("pwm1_enable")).unwrap().trim(), "1");

        // Crossing threshold reverts to saved auto mode and marks failsafe_triggered
        assert!(mgr.check_thermal_failsafe(Some(86.0)));
        assert!(mgr.failsafe_triggered());
        assert_eq!(fs::read_to_string(h0.join("pwm1_enable")).unwrap().trim(), "2");

        // Setting manual again clears failsafe_triggered; exit restores auto
        mgr.set_fan("amdgpu:1", "manual", Some(45)).unwrap();
        assert!(!mgr.failsafe_triggered());
        mgr.restore_all_auto();
        assert_eq!(fs::read_to_string(h0.join("pwm1_enable")).unwrap().trim(), "2");

        let _ = fs::remove_dir_all(&root);
    }
}

use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};
use std::env;
use std::fs;
use std::path::{Path, PathBuf};

pub fn default_allowed_cidrs() -> Vec<String> {
    vec![
        "127.0.0.0/8".into(),
        "::1/128".into(),
        "100.64.0.0/10".into(),
        "10.0.0.0/8".into(),
        "172.16.0.0/12".into(),
        "192.168.0.0/16".into(),
    ]
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct DisplayConfig {
    pub backend: String,
    pub physical_connector: String,
    pub physical_mode: String,
    pub virtual_connector: String,
    pub virtual_mode: String,
}

impl Default for DisplayConfig {
    fn default() -> Self {
        Self {
            backend: "auto".into(),
            physical_connector: String::new(),
            physical_mode: String::new(),
            virtual_connector: "Virtual-1".into(),
            virtual_mode: "1920x1080@60.000".into(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct PowerConfig {
    pub inhibit_sleep: bool,
    pub manage_gnome_power: bool,
    pub remote_power_profile: String,
    pub adaptive_boost_profile: String,
    pub adaptive_cpu_high_percent: f64,
    pub adaptive_cpu_low_percent: f64,
    pub adaptive_boost_hold_sec: f64,
    pub adaptive_cooldown_sec: f64,
    pub adaptive_poll_sec: f64,
    pub fan_failsafe_temp_c: f64,
    pub fan_restore_auto_on_exit: bool,
}

impl Default for PowerConfig {
    fn default() -> Self {
        Self {
            inhibit_sleep: true,
            manage_gnome_power: true,
            remote_power_profile: "adaptive".into(),
            adaptive_boost_profile: "balanced".into(),
            adaptive_cpu_high_percent: 40.0,
            adaptive_cpu_low_percent: 15.0,
            adaptive_boost_hold_sec: 10.0,
            adaptive_cooldown_sec: 60.0,
            adaptive_poll_sec: 5.0,
            fan_failsafe_temp_c: 85.0,
            fan_restore_auto_on_exit: true,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct FailsafeConfig {
    pub enabled: bool,
    pub right_click_count: usize,
    pub esc_press_count: usize,
    pub time_window_sec: f64,
    pub keyboard_shortcut_enabled: bool,
    pub device_rescan_sec: f64,
}

impl Default for FailsafeConfig {
    fn default() -> Self {
        Self {
            enabled: true,
            right_click_count: 5,
            esc_press_count: 3,
            time_window_sec: 2.5,
            keyboard_shortcut_enabled: true,
            device_rescan_sec: 3.0,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct ServerConfig {
    pub host: String,
    pub port: u16,
    pub token: String,
    pub socket_path: String,
    pub allowed_cidrs: Vec<String>,
}

impl Default for ServerConfig {
    fn default() -> Self {
        Self {
            host: "127.0.0.1".into(),
            port: 8765,
            token: String::new(),
            socket_path: String::new(),
            allowed_cidrs: default_allowed_cidrs(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct TrayConfig {
    pub enabled: bool,
}

impl Default for TrayConfig {
    fn default() -> Self {
        Self { enabled: true }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Default)]
#[serde(default)]
pub struct RelayConfig {
    pub url: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Default)]
#[serde(default)]
pub struct Config {
    pub display: DisplayConfig,
    pub power: PowerConfig,
    pub failsafe: FailsafeConfig,
    pub server: ServerConfig,
    pub tray: TrayConfig,
    pub relay: RelayConfig,
}

fn home_dir() -> PathBuf {
    env::var_os("HOME")
        .map(PathBuf::from)
        .or_else(|| env::var_os("USERPROFILE").map(PathBuf::from))
        .unwrap_or_else(|| PathBuf::from("."))
}

pub fn default_config_path() -> PathBuf {
    if let Some(p) = env::var_os("AWAY_MODE_CONFIG") {
        let s = p.to_string_lossy();
        if !s.trim().is_empty() {
            return PathBuf::from(s.as_ref());
        }
    }
    if cfg!(windows) {
        let base = env::var_os("APPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(|| home_dir().join("AppData").join("Roaming"));
        base.join("away-mode").join("config.toml")
    } else {
        home_dir().join(".config").join("away-mode").join("config.toml")
    }
}

pub fn default_socket_path() -> PathBuf {
    if let Some(p) = env::var_os("AWAY_MODE_SOCKET") {
        let s = p.to_string_lossy();
        if !s.trim().is_empty() {
            return PathBuf::from(s.as_ref());
        }
    }
    if cfg!(windows) {
        let base = env::var_os("TEMP").map(PathBuf::from).unwrap_or_else(home_dir);
        return base.join("away-mode.sock");
    }
    if let Some(rt) = env::var_os("XDG_RUNTIME_DIR") {
        let p = PathBuf::from(rt);
        if p.is_dir() {
            return p.join("away-mode.sock");
        }
    }
    #[cfg(unix)]
    {
        let uid = unsafe { libc::geteuid() };
        let run_user = PathBuf::from(format!("/run/user/{uid}"));
        if run_user.is_dir() {
            return run_user.join("away-mode.sock");
        }
        return PathBuf::from(format!("/tmp/away-mode-{uid}.sock"));
    }
    #[cfg(not(unix))]
    {
        PathBuf::from("away-mode.sock")
    }
}

pub fn default_device_path() -> PathBuf {
    if cfg!(windows) {
        let base = env::var_os("APPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(|| home_dir().join("AppData").join("Roaming"));
        base.join("away-mode").join("device.json")
    } else {
        home_dir().join(".config").join("away-mode").join("device.json")
    }
}

pub fn default_power_db_path() -> PathBuf {
    if cfg!(windows) {
        let base = env::var_os("APPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(|| home_dir().join("AppData").join("Roaming"));
        base.join("away-mode").join("power_history.db")
    } else {
        home_dir().join(".config").join("away-mode").join("power_history.db")
    }
}

pub fn load_config(path: Option<&Path>) -> Result<Config> {
    let cfg_path = path.map(PathBuf::from).unwrap_or_else(default_config_path);
    if !cfg_path.exists() {
        return Ok(Config::default());
    }
    let raw = fs::read_to_string(&cfg_path)
        .with_context(|| format!("Failed to read config at {}", cfg_path.display()))?;
    let cfg: Config = toml::from_str(&raw)
        .with_context(|| format!("Failed to parse TOML at {}", cfg_path.display()))?;
    Ok(cfg)
}

pub fn save_config(cfg: &Config, path: Option<&Path>) -> Result<PathBuf> {
    let cfg_path = path.map(PathBuf::from).unwrap_or_else(default_config_path);
    if let Some(parent) = cfg_path.parent() {
        fs::create_dir_all(parent)?;
    }
    let text = format!("# away-mode configuration\n\n{}", toml::to_string_pretty(cfg)?);
    fs::write(&cfg_path, text)?;
    Ok(cfg_path)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn config_roundtrip_preserves_fields() {
        let dir = std::env::temp_dir().join(format!("away_mode_cfg_test_{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        let path = dir.join("config.toml");

        let mut cfg = Config::default();
        cfg.relay.url = "https://relay.example.workers.dev".into();
        cfg.power.remote_power_profile = "power-saver".into();
        cfg.server.port = 9999;

        save_config(&cfg, Some(&path)).unwrap();
        let loaded = load_config(Some(&path)).unwrap();
        assert_eq!(cfg, loaded);

        let _ = fs::remove_dir_all(&dir);
    }
}

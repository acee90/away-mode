use crate::config::DisplayConfig;
use anyhow::{anyhow, Result};
use async_trait::async_trait;
use std::env;
use std::process::Command;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Instant;
use tokio::sync::watch;
use tracing::{info, warn};

#[async_trait]
pub trait DisplayBackend: Send + Sync {
    async fn enter_remote(&self) -> Result<()>;
    async fn enter_normal(&self) -> Result<()>;
    fn using_dpms_fallback(&self) -> bool {
        false
    }
    fn dpms_entered_at(&self) -> Option<Instant> {
        None
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MonitorInfo {
    pub connector: String,
    pub current_mode: String,
    pub is_primary: bool,
    pub is_virtual: bool,
}

pub fn parse_gdctl_show(output: &str) -> Vec<MonitorInfo> {
    let mut monitors: Vec<MonitorInfo> = Vec::new();
    let mut in_monitor = false;
    let mut expect_current_mode = false;
    let mut in_logical_primary = false;
    let mut primary_conns: Vec<String> = Vec::new();

    for line in output.lines() {
        if line.contains("Logical monitor") {
            in_monitor = false;
            expect_current_mode = false;
            let lower = line.to_lowercase();
            in_logical_primary = line.contains("Primary: yes") || lower.contains("primary");
            continue;
        }
        if let Some(idx) = line.find("Monitor ") {
            if !line.contains("Monitors:") {
                let rest = &line[idx + "Monitor ".len()..];
                let conn = rest.split_whitespace().next().unwrap_or("").trim();
                if !conn.is_empty() {
                    let is_virt = conn.to_lowercase().starts_with("virtual");
                    monitors.push(MonitorInfo {
                        connector: conn.to_string(),
                        current_mode: String::new(),
                        is_primary: false,
                        is_virtual: is_virt,
                    });
                    in_monitor = true;
                    expect_current_mode = false;
                    continue;
                }
            }
        }
        if in_monitor && line.contains("Current mode") {
            if let Some(mode) = extract_mode(line) {
                if let Some(last) = monitors.last_mut() {
                    last.current_mode = mode;
                }
                expect_current_mode = false;
            } else {
                expect_current_mode = true;
            }
            continue;
        }
        if expect_current_mode {
            if let Some(mode) = extract_mode(line) {
                if let Some(last) = monitors.last_mut() {
                    last.current_mode = mode;
                }
            }
            expect_current_mode = false;
            continue;
        }
        if in_logical_primary {
            let trimmed = line.trim().trim_start_matches(['├', '└', '│', '─', ' ']);
            if let Some(tok) = trimmed.split_whitespace().next() {
                if tok.contains('-') {
                    primary_conns.push(tok.to_string());
                }
            }
        }
    }

    for mon in &mut monitors {
        if primary_conns.contains(&mon.connector) {
            mon.is_primary = true;
        }
    }
    monitors
}

fn extract_mode(line: &str) -> Option<String> {
    for tok in line.split(|c: char| c.is_whitespace() || c == '└' || c == '├' || c == '─' || c == '│') {
        if let Some((res, freq)) = tok.split_once('@') {
            if let Some((w, h)) = res.split_once('x') {
                if !w.is_empty()
                    && !h.is_empty()
                    && w.chars().all(|c| c.is_ascii_digit())
                    && h.chars().all(|c| c.is_ascii_digit())
                    && !freq.is_empty()
                    && freq.chars().all(|c| c.is_ascii_digit() || c == '.')
                {
                    return Some(tok.to_string());
                }
            }
        }
    }
    None
}

fn run_cmd(program: &str, args: &[&str]) -> Result<String> {
    let out = Command::new(program)
        .args(args)
        .output()
        .map_err(|e| anyhow!("Failed to run {program}: {e}"))?;
    if !out.status.success() {
        let stderr = String::from_utf8_lossy(&out.stderr);
        return Err(anyhow!(
            "Command failed ({:?}): {} {}\n{}",
            out.status.code(),
            program,
            args.join(" "),
            stderr.trim()
        ));
    }
    Ok(String::from_utf8_lossy(&out.stdout).to_string())
}

#[cfg(target_os = "linux")]
async fn mutter_power_save_get() -> Option<i32> {
    let conn = zbus::Connection::session().await.ok()?;
    let proxy = zbus::Proxy::new(
        &conn,
        "org.gnome.Mutter.DisplayConfig",
        "/org/gnome/Mutter/DisplayConfig",
        "org.gnome.Mutter.DisplayConfig",
    )
    .await
    .ok()?;
    proxy.get_property::<i32>("PowerSaveMode").await.ok()
}

#[cfg(target_os = "linux")]
async fn mutter_power_save_set(mode: i32) -> Result<()> {
    let conn = zbus::Connection::session().await?;
    let proxy = zbus::Proxy::new(
        &conn,
        "org.gnome.Mutter.DisplayConfig",
        "/org/gnome/Mutter/DisplayConfig",
        "org.gnome.Mutter.DisplayConfig",
    )
    .await?;
    proxy
        .set_property("PowerSaveMode", mode)
        .await
        .map_err(|e| anyhow!("Failed to set Mutter PowerSaveMode={mode}: {e}"))?;
    Ok(())
}

#[cfg(not(target_os = "linux"))]
async fn mutter_power_save_get() -> Option<i32> {
    None
}

#[cfg(not(target_os = "linux"))]
async fn mutter_power_save_set(_mode: i32) -> Result<()> {
    Err(anyhow!("Mutter PowerSaveMode is only supported on Linux"))
}

pub struct GnomeWaylandBackend {
    cfg: DisplayConfig,
    saved_physical: Mutex<(String, String)>,
    using_dpms: Arc<AtomicBool>,
    dpms_entered: Mutex<Option<Instant>>,
    keeper_stop: Mutex<Option<watch::Sender<bool>>>,
}

impl GnomeWaylandBackend {
    pub fn new(cfg: DisplayConfig) -> Self {
        let phys = cfg.physical_connector.clone();
        let mode = cfg.physical_mode.clone();
        Self {
            cfg,
            saved_physical: Mutex::new((phys, mode)),
            using_dpms: Arc::new(AtomicBool::new(false)),
            dpms_entered: Mutex::new(None),
            keeper_stop: Mutex::new(None),
        }
    }

    fn detect_monitors(&self) -> Result<(String, String, String, String, bool)> {
        let out = run_cmd("gdctl", &["show"])?;
        let parsed = parse_gdctl_show(&out);
        let virt = self.cfg.virtual_connector.clone();
        let virt_mode = self.cfg.virtual_mode.clone();

        let (mut phys, mut phys_mode) = {
            let guard = self.saved_physical.lock().unwrap();
            guard.clone()
        };

        if phys.is_empty() || phys_mode.is_empty() {
            for m in &parsed {
                if !m.is_virtual && !m.connector.starts_with("Meta-") && m.connector != virt {
                    if phys.is_empty() {
                        phys = m.connector.clone();
                    }
                    if phys_mode.is_empty() && !m.current_mode.is_empty() {
                        phys_mode = m.current_mode.clone();
                    }
                    break;
                }
            }
            let mut guard = self.saved_physical.lock().unwrap();
            *guard = (phys.clone(), phys_mode.clone());
        }

        let has_virtual = parsed.iter().any(|m| m.connector == virt);
        Ok((phys, phys_mode, virt, virt_mode, has_virtual))
    }

    fn build_gdctl_args(connector: &str, mode: &str, primary: bool, right_of: Option<&str>) -> Vec<String> {
        let mut args = vec!["--logical-monitor".into()];
        if primary {
            args.push("--primary".into());
        }
        if let Some(ro) = right_of {
            args.push("--right-of".into());
            args.push(ro.into());
        }
        args.push("--monitor".into());
        args.push(connector.into());
        if !mode.is_empty() {
            args.push("--mode".into());
            args.push(mode.into());
        }
        args
    }

    fn start_dpms_keeper(&self) {
        self.stop_dpms_keeper();
        let (tx, mut rx) = watch::channel(false);
        *self.keeper_stop.lock().unwrap() = Some(tx);
        let flag = Arc::clone(&self.using_dpms);
        tokio::spawn(async move {
            loop {
                tokio::select! {
                    _ = tokio::time::sleep(std::time::Duration::from_millis(500)) => {
                        if !flag.load(Ordering::Relaxed) {
                            break;
                        }
                        if let Some(cur) = mutter_power_save_get().await {
                            if cur != 3 && flag.load(Ordering::Relaxed) {
                                info!("Mutter PowerSaveMode changed to {} during REMOTE mode; re-applying OFF", cur);
                                if let Err(err) = mutter_power_save_set(3).await {
                                    warn!("Failed to re-apply PowerSaveMode=3: {err}");
                                }
                            }
                        }
                    }
                    _ = rx.changed() => {
                        if *rx.borrow() {
                            break;
                        }
                    }
                }
            }
        });
    }

    fn stop_dpms_keeper(&self) {
        if let Some(tx) = self.keeper_stop.lock().unwrap().take() {
            let _ = tx.send(true);
        }
    }
}

#[async_trait]
impl DisplayBackend for GnomeWaylandBackend {
    async fn enter_remote(&self) -> Result<()> {
        let (phys, phys_mode, virt, virt_mode, has_virtual) = self.detect_monitors()?;
        if !has_virtual {
            info!("No virtual display found; turning off monitor via GNOME PowerSaveMode (DPMS)");
            self.using_dpms.store(true, Ordering::Relaxed);
            *self.dpms_entered.lock().unwrap() = Some(Instant::now());
            mutter_power_save_set(3).await?;
            self.start_dpms_keeper();
            return Ok(());
        }

        self.using_dpms.store(false, Ordering::Relaxed);
        if phys.is_empty() {
            return Err(anyhow!("Could not detect physical monitor connector"));
        }

        let mut step1 = vec!["set".to_string()];
        step1.extend(Self::build_gdctl_args(&virt, &virt_mode, true, None));
        step1.extend(Self::build_gdctl_args(&phys, &phys_mode, false, Some(&virt)));
        let step1_refs: Vec<&str> = step1.iter().map(|s| s.as_str()).collect();
        if let Err(err) = run_cmd("gdctl", &step1_refs) {
            warn!("Step 1 dual-monitor transition warning: {err}");
        }

        let mut step2 = vec!["set".to_string()];
        step2.extend(Self::build_gdctl_args(&virt, &virt_mode, true, None));
        let step2_refs: Vec<&str> = step2.iter().map(|s| s.as_str()).collect();
        run_cmd("gdctl", &step2_refs)?;
        info!("Switched to REMOTE display: primary={}, physical={} OFF", virt, phys);
        Ok(())
    }

    async fn enter_normal(&self) -> Result<()> {
        if self.using_dpms.swap(false, Ordering::Relaxed) {
            self.stop_dpms_keeper();
            mutter_power_save_set(0).await?;
            info!("Woke monitor via GNOME PowerSaveMode");
            return Ok(());
        }

        let (phys, phys_mode, virt, virt_mode, _) = self.detect_monitors()?;
        if phys.is_empty() {
            return Err(anyhow!("Could not detect physical monitor connector"));
        }

        let mut step1 = vec!["set".to_string()];
        step1.extend(Self::build_gdctl_args(&phys, &phys_mode, true, None));
        step1.extend(Self::build_gdctl_args(&virt, &virt_mode, false, Some(&phys)));
        let step1_refs: Vec<&str> = step1.iter().map(|s| s.as_str()).collect();
        if let Err(err) = run_cmd("gdctl", &step1_refs) {
            warn!("Step 1 dual-monitor restore warning: {err}");
        }

        let mut step2 = vec!["set".to_string()];
        step2.extend(Self::build_gdctl_args(&phys, &phys_mode, true, None));
        let step2_refs: Vec<&str> = step2.iter().map(|s| s.as_str()).collect();
        run_cmd("gdctl", &step2_refs)?;
        info!("Switched to NORMAL display: primary={}, virtual={} OFF", phys, virt);
        Ok(())
    }

    fn using_dpms_fallback(&self) -> bool {
        self.using_dpms.load(Ordering::Relaxed)
    }

    fn dpms_entered_at(&self) -> Option<Instant> {
        *self.dpms_entered.lock().unwrap()
    }
}

pub struct X11Backend {
    cfg: DisplayConfig,
    saved_physical: Mutex<String>,
    using_dpms: AtomicBool,
    dpms_entered: Mutex<Option<Instant>>,
}

impl X11Backend {
    pub fn new(cfg: DisplayConfig) -> Self {
        let phys = cfg.physical_connector.clone();
        Self {
            cfg,
            saved_physical: Mutex::new(phys),
            using_dpms: AtomicBool::new(false),
            dpms_entered: Mutex::new(None),
        }
    }

    fn query_outputs(&self) -> Result<(String, bool)> {
        let out = run_cmd("xrandr", &["--query"])?;
        let mut phys = self.saved_physical.lock().unwrap().clone();
        let virt = &self.cfg.virtual_connector;
        let mut has_virt = false;

        for line in out.lines() {
            let Some(conn) = line.split_whitespace().next() else {
                continue;
            };
            if conn == virt && (line.contains("connected") || line.contains("disconnected")) {
                has_virt = true;
            }
            if phys.is_empty()
                && line.contains(" connected")
                && conn != virt
                && !conn.to_lowercase().starts_with("virtual")
            {
                phys = conn.to_string();
                *self.saved_physical.lock().unwrap() = phys.clone();
            }
        }
        if phys.is_empty() {
            return Err(anyhow!("Could not detect physical X11 output"));
        }
        Ok((phys, has_virt))
    }
}

#[async_trait]
impl DisplayBackend for X11Backend {
    async fn enter_remote(&self) -> Result<()> {
        let (phys, has_virt) = self.query_outputs()?;
        if !has_virt {
            info!("No virtual X11 output found; turning off monitor via xset dpms");
            self.using_dpms.store(true, Ordering::Relaxed);
            *self.dpms_entered.lock().unwrap() = Some(Instant::now());
            run_cmd("xset", &["dpms", "force", "off"])?;
            return Ok(());
        }
        self.using_dpms.store(false, Ordering::Relaxed);
        let virt = &self.cfg.virtual_connector;
        let vmode = self.cfg.virtual_mode.split('@').next().unwrap_or("");
        if vmode.is_empty() {
            run_cmd("xrandr", &["--output", virt, "--primary", "--auto"])?;
        } else {
            run_cmd("xrandr", &["--output", virt, "--primary", "--mode", vmode])?;
        }
        run_cmd("xrandr", &["--output", &phys, "--off"])?;
        Ok(())
    }

    async fn enter_normal(&self) -> Result<()> {
        if self.using_dpms.swap(false, Ordering::Relaxed) {
            run_cmd("xset", &["dpms", "force", "on"])?;
            return Ok(());
        }
        let phys = {
            let cached = self.saved_physical.lock().unwrap().clone();
            if cached.is_empty() {
                self.query_outputs()?.0
            } else {
                cached
            }
        };
        let virt = &self.cfg.virtual_connector;
        let pmode = self.cfg.physical_mode.split('@').next().unwrap_or("");
        if pmode.is_empty() {
            run_cmd("xrandr", &["--output", &phys, "--primary", "--auto"])?;
        } else {
            run_cmd("xrandr", &["--output", &phys, "--primary", "--mode", pmode])?;
        }
        run_cmd("xrandr", &["--output", virt, "--off"])?;
        Ok(())
    }

    fn using_dpms_fallback(&self) -> bool {
        self.using_dpms.load(Ordering::Relaxed)
    }

    fn dpms_entered_at(&self) -> Option<Instant> {
        *self.dpms_entered.lock().unwrap()
    }
}

#[cfg(windows)]
pub struct WindowsDisplayBackend {
    using_dpms: AtomicBool,
    dpms_entered: Mutex<Option<Instant>>,
}

#[cfg(windows)]
impl WindowsDisplayBackend {
    pub fn new(_cfg: DisplayConfig) -> Self {
        Self {
            using_dpms: AtomicBool::new(false),
            dpms_entered: Mutex::new(None),
        }
    }

    fn set_monitor_power(state: isize) {
        use windows_sys::Win32::UI::Input::KeyboardAndMouse::{mouse_event, MOUSEEVENTF_MOVE};
        use windows_sys::Win32::UI::WindowsAndMessaging::{PostMessageW, HWND_BROADCAST, SC_MONITORPOWER, WM_SYSCOMMAND};
        unsafe {
            PostMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER as usize, state);
            if state == -1 {
                mouse_event(MOUSEEVENTF_MOVE, 0, 0, 0, 0);
            }
        }
    }
}

#[cfg(windows)]
#[async_trait]
impl DisplayBackend for WindowsDisplayBackend {
    async fn enter_remote(&self) -> Result<()> {
        self.using_dpms.store(true, Ordering::Relaxed);
        *self.dpms_entered.lock().unwrap() = Some(Instant::now());
        Self::set_monitor_power(2);
        Ok(())
    }

    async fn enter_normal(&self) -> Result<()> {
        self.using_dpms.store(false, Ordering::Relaxed);
        Self::set_monitor_power(-1);
        Ok(())
    }

    fn using_dpms_fallback(&self) -> bool {
        self.using_dpms.load(Ordering::Relaxed)
    }

    fn dpms_entered_at(&self) -> Option<Instant> {
        *self.dpms_entered.lock().unwrap()
    }
}

#[derive(Default)]
pub struct MockDisplayBackend {
    pub events: Mutex<Vec<String>>,
}

#[async_trait]
impl DisplayBackend for MockDisplayBackend {
    async fn enter_remote(&self) -> Result<()> {
        self.events.lock().unwrap().push("enter_remote".into());
        Ok(())
    }

    async fn enter_normal(&self) -> Result<()> {
        self.events.lock().unwrap().push("enter_normal".into());
        Ok(())
    }
}

pub fn create_display_backend(cfg: &DisplayConfig) -> Result<Arc<dyn DisplayBackend>> {
    let mut backend = cfg.backend.to_lowercase();
    if backend == "auto" {
        if cfg!(windows) {
            backend = "windows".into();
        } else {
            let st = env::var("XDG_SESSION_TYPE").unwrap_or_default().to_lowercase();
            backend = if st == "x11" { "x11".into() } else { "wayland".into() };
        }
    }
    match backend.as_str() {
        "wayland" => Ok(Arc::new(GnomeWaylandBackend::new(cfg.clone()))),
        "x11" => Ok(Arc::new(X11Backend::new(cfg.clone()))),
        #[cfg(windows)]
        "windows" => Ok(Arc::new(WindowsDisplayBackend::new(cfg.clone()))),
        "mock" => Ok(Arc::new(MockDisplayBackend::default())),
        other => Err(anyhow!("Unknown display backend: {other}")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_gdctl_multiline_output() {
        let sample = "Monitors:\n├──Monitor DP-3 (LG Electronics 32\")\n│  ├──Current mode\n│  │   └──3840x2160@59.997\nLogical monitors:\n└──Logical monitor #1 (Primary: yes)\n    └──DP-3\n";
        let mons = parse_gdctl_show(sample);
        assert_eq!(mons.len(), 1);
        assert_eq!(mons[0].connector, "DP-3");
        assert_eq!(mons[0].current_mode, "3840x2160@59.997");
        assert!(mons[0].is_primary);
        assert!(!mons[0].is_virtual);
    }
}

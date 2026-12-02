use crate::config::FailsafeConfig;
use std::collections::{HashSet, VecDeque};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};
use tracing::{info, warn};

pub const BUS_VIRTUAL: u16 = 0x06;
pub const BTN_RIGHT: u16 = 0x111;
pub const KEY_ESC: u16 = 1;
pub const KEY_M: u16 = 50;
pub const KEY_LEFTCTRL: u16 = 29;
pub const KEY_RIGHTCTRL: u16 = 97;
pub const KEY_LEFTALT: u16 = 56;
pub const KEY_RIGHTALT: u16 = 100;

const VIRTUAL_NAME_MARKERS: [&str; 12] = [
    "virtual",
    "uinput",
    "rustdesk",
    "sunshine",
    "moonlight",
    "ydotool",
    "xtest",
    "libei",
    "wolf",
    "gnome-remote-desktop",
    "spice",
    "vnc",
];

pub fn is_physical_input_device(name: &str, phys: &str, bustype: u16) -> bool {
    if bustype == BUS_VIRTUAL {
        return false;
    }
    let lower = name.to_lowercase();
    if VIRTUAL_NAME_MARKERS.iter().any(|m| lower.contains(m)) {
        return false;
    }
    if phys.trim().is_empty() {
        return false;
    }
    true
}

pub struct MultiTapDetector {
    target_code: u16,
    required_count: usize,
    window_sec: f64,
    timestamps: VecDeque<f64>,
}

impl MultiTapDetector {
    pub fn new(target_code: u16, required_count: usize, window_sec: f64) -> Self {
        Self {
            target_code,
            required_count: required_count.max(1),
            window_sec,
            timestamps: VecDeque::with_capacity(required_count.max(1)),
        }
    }

    pub fn feed(&mut self, code: u16, value: i32, timestamp: f64) -> bool {
        if code != self.target_code || value != 1 {
            return false;
        }
        if self.timestamps.len() == self.required_count {
            self.timestamps.pop_front();
        }
        self.timestamps.push_back(timestamp);
        if self.timestamps.len() == self.required_count {
            let first = *self.timestamps.front().unwrap();
            let last = *self.timestamps.back().unwrap();
            if (last - first) <= self.window_sec {
                self.timestamps.clear();
                return true;
            }
        }
        false
    }
}

pub struct KeyboardShortcutDetector {
    pressed: HashSet<u16>,
}

impl KeyboardShortcutDetector {
    pub fn new() -> Self {
        Self {
            pressed: HashSet::new(),
        }
    }

    pub fn feed(&mut self, code: u16, value: i32) -> bool {
        if value == 1 {
            self.pressed.insert(code);
            if code == KEY_M {
                let has_ctrl = self.pressed.contains(&KEY_LEFTCTRL) || self.pressed.contains(&KEY_RIGHTCTRL);
                let has_alt = self.pressed.contains(&KEY_LEFTALT) || self.pressed.contains(&KEY_RIGHTALT);
                if has_ctrl && has_alt {
                    return true;
                }
            }
        } else if value == 0 {
            self.pressed.remove(&code);
        }
        false
    }
}

pub struct MouseMoveWakeDetector {
    threshold: i64,
    window_sec: f64,
    samples: VecDeque<(f64, i64)>,
    total: i64,
}

impl MouseMoveWakeDetector {
    pub fn new(threshold: i64, window_sec: f64) -> Self {
        Self {
            threshold: threshold.max(1),
            window_sec,
            samples: VecDeque::new(),
            total: 0,
        }
    }

    pub fn feed(&mut self, delta: i32, timestamp: f64) -> bool {
        if delta == 0 {
            return false;
        }
        let cutoff = timestamp - self.window_sec;
        while let Some(&(t, mag)) = self.samples.front() {
            if t < cutoff {
                self.samples.pop_front();
                self.total -= mag;
            } else {
                break;
            }
        }
        let mag = (delta as i64).abs();
        self.samples.push_back((timestamp, mag));
        self.total += mag;
        if self.total >= self.threshold {
            self.reset();
            return true;
        }
        false
    }

    pub fn reset(&mut self) {
        self.samples.clear();
        self.total = 0;
    }
}

pub struct FailsafeMonitor {
    stop: Arc<AtomicBool>,
    handle: Option<JoinHandle<()>>,
}

impl FailsafeMonitor {
    pub fn start(
        cfg: FailsafeConfig,
        on_trigger: Arc<dyn Fn(&str) + Send + Sync>,
        should_sync_dpms_wake: Arc<dyn Fn() -> bool + Send + Sync>,
    ) -> Self {
        let stop = Arc::new(AtomicBool::new(false));
        if !cfg.enabled {
            info!("Failsafe monitor disabled by configuration");
            return Self { stop, handle: None };
        }

        #[cfg(target_os = "linux")]
        let handle = {
            let stop_flag = Arc::clone(&stop);
            Some(thread::spawn(move || {
                run_linux_evdev(cfg, stop_flag, on_trigger, should_sync_dpms_wake);
            }))
        };
        #[cfg(not(target_os = "linux"))]
        let handle = {
            let _ = (on_trigger, should_sync_dpms_wake);
            None
        };

        info!("Failsafe monitor started");
        Self { stop, handle }
    }

    pub fn stop(&mut self) {
        self.stop.store(true, Ordering::Relaxed);
        if let Some(h) = self.handle.take() {
            let _ = h.join();
        }
        info!("Failsafe monitor stopped");
    }
}

#[cfg(target_os = "linux")]
fn run_linux_evdev(
    cfg: FailsafeConfig,
    stop: Arc<AtomicBool>,
    on_trigger: Arc<dyn Fn(&str) + Send + Sync>,
    should_sync_dpms_wake: Arc<dyn Fn() -> bool + Send + Sync>,
) {
    use evdev::{Device, EventType, Key};
    use std::os::fd::AsRawFd;

    struct MonitoredDevice {
        path: String,
        name: String,
        dev: Device,
        is_mouse: bool,
        is_kb: bool,
        kb: KeyboardShortcutDetector,
    }

    let mut devices: Vec<MonitoredDevice> = Vec::new();
    let mut right_click = MultiTapDetector::new(BTN_RIGHT, cfg.right_click_count, cfg.time_window_sec);
    let mut esc_tap = MultiTapDetector::new(KEY_ESC, cfg.esc_press_count, cfg.time_window_sec);
    let mut mouse_wake = MouseMoveWakeDetector::new(100, 0.8);
    let start_instant = Instant::now();
    let mut last_scan = Instant::now() - Duration::from_secs(60);

    while !stop.load(Ordering::Relaxed) {
        if last_scan.elapsed().as_secs_f64() >= cfg.device_rescan_sec {
            last_scan = Instant::now();
            let mut found_paths = HashSet::new();
            let mut candidate_paths = Vec::new();
            if let Ok(entries) = std::fs::read_dir("/dev/input") {
                for entry in entries.flatten() {
                    let p = entry.path();
                    if let Some(name) = p.file_name().and_then(|s| s.to_str()) {
                        if name.starts_with("event") {
                            let s = p.to_string_lossy().to_string();
                            found_paths.insert(s.clone());
                            candidate_paths.push(s);
                        }
                    }
                }
            }
            devices.retain(|d| found_paths.contains(&d.path));
            candidate_paths.sort();

            for path in candidate_paths {
                if devices.iter().any(|d| d.path == path) {
                    continue;
                }
                let Ok(dev) = Device::open(&path) else {
                    continue;
                };
                let name = dev.name().unwrap_or("").to_string();
                let phys = dev.physical_path().unwrap_or("").to_string();
                let bustype = dev.input_id().bus_type().0;
                if !is_physical_input_device(&name, &phys, bustype) {
                    continue;
                }
                let keys = dev.supported_keys();
                let rels = dev.supported_relative_axes();
                let abss = dev.supported_absolute_axes();
                let has_right = keys.map(|k| k.contains(Key::BTN_RIGHT)).unwrap_or(false);
                let has_axis = rels.is_some() || abss.is_some();
                let is_mouse = has_right && has_axis;
                let is_kb = cfg.keyboard_shortcut_enabled
                    && keys
                        .map(|k| {
                            k.contains(Key::KEY_ESC)
                                || (k.contains(Key::KEY_M)
                                    && (k.contains(Key::KEY_LEFTCTRL) || k.contains(Key::KEY_RIGHTCTRL))
                                    && (k.contains(Key::KEY_LEFTALT) || k.contains(Key::KEY_RIGHTALT)))
                        })
                        .unwrap_or(false);
                if !is_mouse && !is_kb {
                    continue;
                }

                // Set O_NONBLOCK so fetch_events never blocks
                let fd = dev.as_raw_fd();
                unsafe {
                    let flags = libc::fcntl(fd, libc::F_GETFL);
                    if flags >= 0 {
                        libc::fcntl(fd, libc::F_SETFL, flags | libc::O_NONBLOCK);
                    }
                }
                let role = match (is_mouse, is_kb) {
                    (true, true) => "mouse+kb",
                    (true, false) => "mouse",
                    _ => "keyboard",
                };
                info!("Monitoring physical {}: {} ({})", role, name, path);
                devices.push(MonitoredDevice {
                    path,
                    name,
                    dev,
                    is_mouse,
                    is_kb,
                    kb: KeyboardShortcutDetector::new(),
                });
            }
        }

        if devices.is_empty() {
            thread::sleep(Duration::from_millis(250));
            continue;
        }

        let mut pollfds: Vec<libc::pollfd> = devices
            .iter()
            .map(|d| libc::pollfd {
                fd: d.dev.as_raw_fd(),
                events: libc::POLLIN,
                revents: 0,
            })
            .collect();

        let rc = unsafe { libc::poll(pollfds.as_mut_ptr(), pollfds.len() as libc::nfds_t, 500) };
        if rc <= 0 {
            continue;
        }

        let now_sec = start_instant.elapsed().as_secs_f64();
        let mut disconnected: Vec<usize> = Vec::new();
        for (idx, pfd) in pollfds.iter().enumerate() {
            if (pfd.revents & (libc::POLLERR | libc::POLLHUP | libc::POLLNVAL)) != 0 {
                disconnected.push(idx);
                continue;
            }
            if (pfd.revents & libc::POLLIN) == 0 {
                continue;
            }
            let d = &mut devices[idx];
            match d.dev.fetch_events() {
                Ok(iter) => {
                    for ev in iter {
                        let etype = ev.event_type();
                        let code = ev.code();
                        let val = ev.value();

                        if should_sync_dpms_wake() {
                            let woke = if etype == EventType::KEY && val == 1 {
                                true
                            } else if etype == EventType::RELATIVE && matches!(code, 0 | 1 | 6 | 8) {
                                mouse_wake.feed(val, now_sec)
                            } else {
                                false
                            };
                            if woke {
                                info!(
                                    "Physical input detected while in DPMS mode ({}, type={:?}, code={}, value={}); syncing state to NORMAL",
                                    d.name, etype, code, val
                                );
                                mouse_wake.reset();
                                on_trigger("display_woke_to_normal");
                                break;
                            }
                        }

                        if etype != EventType::KEY {
                            continue;
                        }
                        if d.is_mouse && right_click.feed(code, val, now_sec) {
                            warn!("Failsafe triggered: physical mouse right-click sequence");
                            on_trigger("failsafe_mouse_right_click");
                        }
                        if d.is_kb {
                            if esc_tap.feed(code, val, now_sec) {
                                warn!("Failsafe triggered: physical keyboard ESC sequence");
                                on_trigger("failsafe_keyboard_esc");
                            }
                            if d.kb.feed(code, val) {
                                warn!("Failsafe triggered: physical keyboard Ctrl+Alt+M");
                                on_trigger("failsafe_keyboard_shortcut");
                            }
                        }
                    }
                }
                Err(err) if err.kind() == std::io::ErrorKind::WouldBlock => {}
                Err(_) => disconnected.push(idx),
            }
        }
        for idx in disconnected.into_iter().rev() {
            let removed = devices.remove(idx);
            info!("Detached physical input device: {}", removed.path);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn physical_device_filtering() {
        assert!(is_physical_input_device("Logitech G Pro", "usb-0000:00:14.0-1/input0", 0x03));
        assert!(!is_physical_input_device("Some Mouse", "usb-1", BUS_VIRTUAL));
        assert!(!is_physical_input_device("RustDesk Virtual Mouse", "usb-1", 0x03));
        assert!(!is_physical_input_device("Generic Mouse", "", 0x03));
    }

    #[test]
    fn mouse_wake_ignores_jitter_and_triggers_on_shake() {
        let mut mw = MouseMoveWakeDetector::new(100, 0.8);
        assert!(!mw.feed(1, 1.0));
        assert!(!mw.feed(-1, 1.1));
        assert!(!mw.feed(60, 2.0));
        assert!(mw.feed(50, 2.1));
    }

    #[test]
    fn right_click_and_shortcut_detectors() {
        let mut rc = MultiTapDetector::new(BTN_RIGHT, 5, 2.5);
        for i in 0..4 {
            assert!(!rc.feed(BTN_RIGHT, 1, 10.0 + (i as f64) * 0.4));
        }
        assert!(rc.feed(BTN_RIGHT, 1, 11.6));

        let mut kb = KeyboardShortcutDetector::new();
        assert!(!kb.feed(KEY_LEFTCTRL, 1));
        assert!(!kb.feed(KEY_M, 1));
        assert!(!kb.feed(KEY_M, 0));
        assert!(!kb.feed(KEY_LEFTALT, 1));
        assert!(kb.feed(KEY_M, 1));
    }
}

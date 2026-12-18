use crate::config::{default_config_path, Config, TrayConfig};
use crate::state::{Mode, StateManager};
use serde_json::Value;
use std::sync::Arc;
use tracing::info;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TrayViewModel {
    pub mode: Mode,
    pub header_label: String,
    pub telemetry_label: String,
    pub toggle_label: String,
    pub panel_label: String,
    pub icon_name: &'static str,
    pub tooltip: String,
    pub profile_mode: String,
}

pub fn build_tray_view_model(status: &Value) -> TrayViewModel {
    let mode_str = status
        .get("mode")
        .and_then(|v| v.as_str())
        .unwrap_or("NORMAL");
    let mode = if mode_str == "REMOTE" {
        Mode::REMOTE
    } else {
        Mode::NORMAL
    };

    let power = status.get("power");
    let profile_mode = power
        .and_then(|p| p.get("profile_mode"))
        .and_then(|v| v.as_str())
        .unwrap_or("adaptive")
        .to_string();
    let active_profile = power
        .and_then(|p| p.get("profile"))
        .and_then(|v| v.as_str())
        .unwrap_or("");
    let total_w = power.and_then(|p| p.get("total_power_w")).and_then(|v| v.as_f64());
    let cpu_w = power.and_then(|p| p.get("cpu_power_w")).and_then(|v| v.as_f64());
    let gpu_w = power.and_then(|p| p.get("gpu_power_w")).and_then(|v| v.as_f64());
    let today_wh = power
        .and_then(|p| p.get("stats"))
        .and_then(|s| s.get("history"))
        .and_then(|h| h.get("today"))
        .and_then(|t| t.get("saved_wh"))
        .and_then(|v| v.as_f64());
    let today_won = power
        .and_then(|p| p.get("stats"))
        .and_then(|s| s.get("history"))
        .and_then(|h| h.get("today"))
        .and_then(|t| t.get("saved_won"))
        .and_then(|v| v.as_f64());

    let profile_ko = match profile_mode.as_str() {
        "adaptive" => "자동",
        "power-saver" => "절전",
        "balanced" => "균형",
        "performance" => "고성능",
        "none" => "유지",
        other => other,
    };

    let (header_label, toggle_label, panel_label, icon_name) = match mode {
        Mode::NORMAL => (
            "● Away Mode — 모니터 ON".to_string(),
            "모니터 끄기 (Away Mode 켜기)".to_string(),
            "모니터 ON".to_string(),
            "video-display-symbolic",
        ),
        Mode::REMOTE => (
            "☾ Away Mode — 모니터 OFF (원격)".to_string(),
            "모니터 켜기 (Away Mode 끄기)".to_string(),
            "모니터 OFF".to_string(),
            "preferences-desktop-remote-desktop-symbolic",
        ),
    };

    let mut telemetry_parts: Vec<String> = Vec::new();
    if let Some(w) = total_w {
        telemetry_parts.push(format!("{w:.1}W"));
    }
    if !active_profile.is_empty() {
        telemetry_parts.push(format!("프로필: {profile_ko} ({active_profile})"));
    } else {
        telemetry_parts.push(format!("프로필: {profile_ko}"));
    }
    if let (Some(wh), Some(won)) = (today_wh, today_won) {
        if wh > 0.0 {
            telemetry_parts.push(format!("오늘 절감 {wh:.1}Wh ({won:.0}원)"));
        }
    }
    let telemetry_label = format!("⚡ {}", telemetry_parts.join(" · "));

    let mut tip_lines: Vec<String> = vec![match mode {
        Mode::NORMAL => "Away Mode · 모니터 ON".to_string(),
        Mode::REMOTE => "Away Mode · 모니터 OFF (원격)".to_string(),
    }];
    if let Some(w) = total_w {
        let mut detail = format!("전력 {w:.1}W");
        if let (Some(cw), Some(gw)) = (cpu_w, gpu_w) {
            detail.push_str(&format!(" (CPU {cw:.1}W / GPU {gw:.1}W)"));
        }
        tip_lines.push(detail);
    }
    tip_lines.push(format!("원격 프로필: {profile_ko}"));
    if let Some(fans) = power.and_then(|p| p.get("fans")).and_then(|f| f.as_array()) {
        let mut fan_parts = Vec::new();
        for f in fans.iter().take(3) {
            let fname = f.get("name").and_then(|v| v.as_str()).unwrap_or("Fan");
            let rpm = f.get("rpm").and_then(|v| v.as_u64());
            let pct = f.get("percent").and_then(|v| v.as_u64());
            let fmode = f.get("mode").and_then(|v| v.as_str()).unwrap_or("auto");
            let detail = match (rpm, pct) {
                (Some(r), Some(p)) if fmode == "manual" => format!("{fname} {r} RPM ({p}%)"),
                (Some(r), _) => format!("{fname} {r} RPM ({fmode})"),
                (None, Some(p)) => format!("{fname} {p}%"),
                (None, None) => continue,
            };
            fan_parts.push(detail);
        }
        if !fan_parts.is_empty() {
            tip_lines.push(format!("팬: {}", fan_parts.join(", ")));
        }
    }
    if let (Some(wh), Some(won)) = (today_wh, today_won) {
        if wh > 0.0 {
            tip_lines.push(format!("오늘 절감: {wh:.1}Wh ({won:.0}원)"));
        }
    }
    let tooltip = tip_lines.join("\n");

    TrayViewModel {
        mode,
        header_label,
        telemetry_label,
        toggle_label,
        panel_label,
        icon_name,
        tooltip,
        profile_mode,
    }
}

/// Build a 32x32 32-bit RGBA `.ico` image for the Windows system tray.
/// NORMAL renders a bright emerald status dot on an illuminated monitor;
/// REMOTE renders a warm amber away-mode indicator on a dimmed monitor.
pub fn build_monitor_ico_bytes(mode: Mode) -> Vec<u8> {
    const W: usize = 32;
    const H: usize = 32;
    let mut pixels = vec![0u8; W * H * 4];

    let mut set_px = |x: usize, y: usize, rgba: [u8; 4]| {
        if x < W && y < H {
            // ICO DIB is bottom-up, BGRA order
            let row = H - 1 - y;
            let idx = (row * W + x) * 4;
            pixels[idx] = rgba[2];
            pixels[idx + 1] = rgba[1];
            pixels[idx + 2] = rgba[0];
            pixels[idx + 3] = rgba[3];
        }
    };

    let (bezel, screen_top, screen_bot, stand, dot_outer, dot_inner) = match mode {
        Mode::NORMAL => (
            [226, 232, 240, 255], // crisp light-slate bezel
            [20, 42, 74, 255],    // illuminated navy-blue top
            [15, 23, 42, 255],    // deep slate bottom
            [148, 163, 184, 255], // metallic stand
            [16, 185, 129, 255],  // emerald halo
            [74, 222, 128, 255],  // bright green core
        ),
        Mode::REMOTE => (
            [148, 163, 184, 255], // dimmed slate bezel
            [9, 13, 24, 255],     // dark off-screen top
            [2, 6, 23, 255],      // near-black bottom
            [100, 116, 139, 255], // muted stand
            [217, 119, 6, 255],   // amber halo
            [251, 191, 36, 255],  // bright amber core
        ),
    };

    // Rounded monitor frame: x in 2..30, y in 3..23
    for y in 3..23 {
        for x in 2..30 {
            let corner = (x == 2 || x == 29) && (y == 3 || y == 22);
            if corner {
                continue;
            }
            let is_edge = x <= 3 || x >= 28 || y <= 4 || y >= 21;
            if is_edge {
                set_px(x, y, bezel);
            } else {
                let t = (y - 5) as f32 / 15.0;
                let lerp = |a: u8, b: u8| -> u8 { ((a as f32) * (1.0 - t) + (b as f32) * t) as u8 };
                set_px(
                    x,
                    y,
                    [
                        lerp(screen_top[0], screen_bot[0]),
                        lerp(screen_top[1], screen_bot[1]),
                        lerp(screen_top[2], screen_bot[2]),
                        255,
                    ],
                );
            }
        }
    }

    // Monitor stand neck & base
    for y in 23..26 {
        for x in 13..19 {
            set_px(x, y, stand);
        }
    }
    for y in 26..29 {
        for x in 9..23 {
            if (x == 9 || x == 22) && y == 28 {
                continue;
            }
            set_px(x, y, stand);
        }
    }

    // Center indicator (NORMAL: glowing emerald dot, REMOTE: amber crescent moon)
    let cx = 16i32;
    let cy = 13i32;
    for y in 7..20 {
        for x in 10..23 {
            let dx = x as i32 - cx;
            let dy = y as i32 - cy;
            let d2 = dx * dx + dy * dy;
            match mode {
                Mode::NORMAL => {
                    if d2 <= 9 {
                        set_px(x, y, dot_inner);
                    } else if d2 <= 20 {
                        set_px(x, y, dot_outer);
                    }
                }
                Mode::REMOTE => {
                    let cdx = x as i32 - (cx + 3);
                    let cdy = y as i32 - (cy - 2);
                    let cutout = cdx * cdx + cdy * cdy <= 14;
                    if !cutout {
                        if d2 <= 16 {
                            set_px(x, y, dot_inner);
                        } else if d2 <= 25 {
                            set_px(x, y, dot_outer);
                        }
                    }
                }
            }
        }
    }

    let and_mask = vec![0u8; W * H / 8];
    let mut bmp_header = Vec::with_capacity(40);
    bmp_header.extend_from_slice(&40u32.to_le_bytes()); // biSize
    bmp_header.extend_from_slice(&(W as i32).to_le_bytes()); // biWidth
    bmp_header.extend_from_slice(&((H * 2) as i32).to_le_bytes()); // biHeight (XOR + AND)
    bmp_header.extend_from_slice(&1u16.to_le_bytes()); // biPlanes
    bmp_header.extend_from_slice(&32u16.to_le_bytes()); // biBitCount
    bmp_header.extend_from_slice(&0u32.to_le_bytes()); // BI_RGB
    bmp_header.extend_from_slice(&((pixels.len() + and_mask.len()) as u32).to_le_bytes());
    bmp_header.extend_from_slice(&0i32.to_le_bytes());
    bmp_header.extend_from_slice(&0i32.to_le_bytes());
    bmp_header.extend_from_slice(&0u32.to_le_bytes());
    bmp_header.extend_from_slice(&0u32.to_le_bytes());

    let image_size = (bmp_header.len() + pixels.len() + and_mask.len()) as u32;
    let mut ico = Vec::with_capacity(6 + 16 + image_size as usize);
    // ICONDIR
    ico.extend_from_slice(&0u16.to_le_bytes());
    ico.extend_from_slice(&1u16.to_le_bytes());
    ico.extend_from_slice(&1u16.to_le_bytes());
    // ICONDIRENTRY
    ico.push(W as u8);
    ico.push(H as u8);
    ico.push(0);
    ico.push(0);
    ico.extend_from_slice(&1u16.to_le_bytes());
    ico.extend_from_slice(&32u16.to_le_bytes());
    ico.extend_from_slice(&image_size.to_le_bytes());
    ico.extend_from_slice(&(6u32 + 16u32).to_le_bytes());
    // Image payload
    ico.extend_from_slice(&bmp_header);
    ico.extend_from_slice(&pixels);
    ico.extend_from_slice(&and_mask);
    ico
}

fn ui_url_for_config(cfg: &Config) -> String {
    let host = match cfg.server.host.trim() {
        "" | "0.0.0.0" | "::" => "127.0.0.1",
        h => h,
    };
    format!("http://{}:{}/ui", host, cfg.server.port)
}

fn open_web_ui(url: &str) {
    #[cfg(target_os = "linux")]
    let _ = std::process::Command::new("xdg-open").arg(url).spawn();
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x08000000;
        let _ = std::process::Command::new("cmd")
            .args(["/C", "start", "", url])
            .creation_flags(CREATE_NO_WINDOW)
            .spawn();
    }
}

fn open_config_file() {
    let path = default_config_path();
    #[cfg(target_os = "linux")]
    let _ = std::process::Command::new("xdg-open").arg(&path).spawn();
    #[cfg(windows)]
    {
        let _ = std::process::Command::new("notepad.exe").arg(&path).spawn();
    }
}

fn open_pair_console() {
    let exe = std::env::current_exe().unwrap_or_else(|_| std::path::PathBuf::from("away-mode"));
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NEW_CONSOLE: u32 = 0x00000010;
        let cmdline = format!("\"{}\" pair", exe.display());
        let _ = std::process::Command::new("cmd.exe")
            .args(["/K", &cmdline])
            .creation_flags(CREATE_NEW_CONSOLE)
            .spawn();
    }
    #[cfg(target_os = "linux")]
    {
        let cmd = format!("'{}' pair; echo; read -p 'Press Enter to close...'", exe.display());
        for (term, args) in [
            ("gnome-terminal", vec!["--", "bash", "-c", cmd.as_str()]),
            ("x-terminal-emulator", vec!["-e", "bash", "-c", cmd.as_str()]),
            ("xterm", vec!["-e", "bash", "-c", cmd.as_str()]),
        ] {
            if std::process::Command::new(term).args(args).spawn().is_ok() {
                break;
            }
        }
    }
}

pub struct TrayHandle {
    stop_fn: Option<Box<dyn FnOnce() + Send>>,
}

impl TrayHandle {
    pub fn start(
        cfg: &Config,
        tray_cfg: &TrayConfig,
        sm: Arc<StateManager>,
        on_exit: Arc<dyn Fn() + Send + Sync>,
    ) -> Self {
        if !tray_cfg.enabled {
            info!("System tray disabled by config");
            return Self { stop_fn: None };
        }
        let ui_url = ui_url_for_config(cfg);

        #[cfg(windows)]
        {
            return Self {
                stop_fn: windows_tray::start_windows_tray(sm, ui_url, on_exit),
            };
        }

        #[cfg(target_os = "linux")]
        {
            return Self {
                stop_fn: linux_tray::start_linux_tray(sm, ui_url, on_exit),
            };
        }

        #[cfg(not(any(windows, target_os = "linux")))]
        {
            let _ = (sm, ui_url, on_exit);
            Self { stop_fn: None }
        }
    }

    pub fn stop(&mut self) {
        if let Some(f) = self.stop_fn.take() {
            f();
        }
    }
}

impl Drop for TrayHandle {
    fn drop(&mut self) {
        self.stop();
    }
}

#[cfg(windows)]
mod windows_tray {
    use super::*;
    use std::ffi::OsStr;
    use std::os::windows::ffi::OsStrExt;
    use std::ptr::{null, null_mut};
    use std::sync::atomic::{AtomicIsize, Ordering};
    use std::thread;
    use tracing::warn;
    use windows_sys::Win32::Foundation::{HWND, LPARAM, LRESULT, POINT, WPARAM};
    use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
    use windows_sys::Win32::UI::Shell::{
        Shell_NotifyIconW, NIF_ICON, NIF_MESSAGE, NIF_TIP, NIM_ADD, NIM_DELETE, NIM_MODIFY,
        NOTIFYICONDATAW,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        AppendMenuW, CreatePopupMenu, CreateWindowExW, DefWindowProcW, DestroyIcon, DestroyMenu,
        DestroyWindow, DispatchMessageW, GetCursorPos, GetMessageW, LoadImageW, PostMessageW,
        PostQuitMessage, RegisterClassW, RegisterWindowMessageW, SetForegroundWindow,
        TrackPopupMenu, TranslateMessage, HICON, IMAGE_ICON, LR_LOADFROMFILE, MF_CHECKED,
        MF_GRAYED, MF_POPUP, MF_SEPARATOR, MF_STRING, MSG, TPM_BOTTOMALIGN, TPM_NONOTIFY,
        TPM_RETURNCMD, TPM_RIGHTBUTTON, WM_CLOSE, WM_DESTROY, WM_LBUTTONDBLCLK, WM_RBUTTONUP,
        WM_USER, WNDCLASSW,
    };

    const WM_TRAYICON: u32 = WM_USER + 1;
    const WM_UPDATE_TRAY: u32 = WM_USER + 2;
    const TRAY_UID: u32 = 1;

    const ID_TOGGLE: usize = 1001;
    const ID_WEB_UI: usize = 1002;
    const ID_PAIR: usize = 1003;
    const ID_CONFIG: usize = 1004;
    const ID_EXIT: usize = 1005;
    const ID_PROF_ADAPTIVE: usize = 1101;
    const ID_PROF_SAVER: usize = 1102;
    const ID_PROF_BALANCED: usize = 1103;
    const ID_PROF_PERF: usize = 1104;
    const ID_PROF_NONE: usize = 1105;

    struct TrayContext {
        sm: Arc<StateManager>,
        rt: tokio::runtime::Handle,
        ui_url: String,
        on_exit: Arc<dyn Fn() + Send + Sync>,
        icon_normal: isize,
        icon_remote: isize,
        taskbar_created_msg: u32,
    }

    static TRAY_CTX: std::sync::Mutex<Option<TrayContext>> = std::sync::Mutex::new(None);
    static TRAY_HWND: AtomicIsize = AtomicIsize::new(0);

    fn wide(s: &str) -> Vec<u16> {
        OsStr::new(s).encode_wide().chain(std::iter::once(0)).collect()
    }

    fn fill_tip(buf: &mut [u16; 128], text: &str) {
        buf.fill(0);
        for (i, unit) in OsStr::new(text).encode_wide().take(127).enumerate() {
            buf[i] = unit;
        }
    }

    fn load_ico(mode: Mode, tag: &str) -> isize {
        let dir = std::env::temp_dir().join("away-mode-tray");
        let _ = std::fs::create_dir_all(&dir);
        let path = dir.join(format!("tray-{tag}.ico"));
        if std::fs::write(&path, build_monitor_ico_bytes(mode)).is_err() {
            return 0;
        }
        let wpath = wide(&path.to_string_lossy());
        unsafe { LoadImageW(null_mut(), wpath.as_ptr(), IMAGE_ICON, 32, 32, LR_LOADFROMFILE) as isize }
    }

    fn apply_notify_icon(hwnd: HWND, action: u32, ctx: &TrayContext) {
        let vm = build_tray_view_model(&ctx.sm.status());
        let mut nid: NOTIFYICONDATAW = unsafe { std::mem::zeroed() };
        nid.cbSize = std::mem::size_of::<NOTIFYICONDATAW>() as u32;
        nid.hWnd = hwnd;
        nid.uID = TRAY_UID;
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
        nid.uCallbackMessage = WM_TRAYICON;
        nid.hIcon = match vm.mode {
            Mode::NORMAL => ctx.icon_normal as HICON,
            Mode::REMOTE => ctx.icon_remote as HICON,
        };
        fill_tip(&mut nid.szTip, &vm.tooltip);
        unsafe {
            Shell_NotifyIconW(action, &nid);
        }
    }

    fn show_context_menu(hwnd: HWND, ctx: &TrayContext) {
        let vm = build_tray_view_model(&ctx.sm.status());
        unsafe {
            let menu = CreatePopupMenu();
            if menu.is_null() {
                return;
            }
            let prof_menu = CreatePopupMenu();

            let h_lbl = wide(&vm.header_label);
            let t_lbl = wide(&vm.telemetry_label);
            let tog_lbl = wide(&vm.toggle_label);
            let prof_lbl = wide("원격 전력 프로필");
            let ui_lbl = wide("웹 제어판 열기...");
            let pair_lbl = wide("기기 연결 (QR 페어링)...");
            let cfg_lbl = wide("설정 파일 열기 (config.toml)");
            let exit_lbl = wide("종료");

            AppendMenuW(menu, MF_STRING | MF_GRAYED, 0, h_lbl.as_ptr());
            AppendMenuW(menu, MF_STRING | MF_GRAYED, 0, t_lbl.as_ptr());
            AppendMenuW(menu, MF_SEPARATOR, 0, null());
            AppendMenuW(menu, MF_STRING, ID_TOGGLE, tog_lbl.as_ptr());

            if !prof_menu.is_null() {
                let profiles = [
                    (ID_PROF_ADAPTIVE, "adaptive", "자동 (Adaptive)"),
                    (ID_PROF_SAVER, "power-saver", "절전 (Power Saver)"),
                    (ID_PROF_BALANCED, "balanced", "균형 (Balanced)"),
                    (ID_PROF_PERF, "performance", "고성능 (Performance)"),
                    (ID_PROF_NONE, "none", "변경 안 함 (None)"),
                ];
                for (id, key, label) in profiles {
                    let w = wide(label);
                    let flags = if vm.profile_mode == key {
                        MF_STRING | MF_CHECKED
                    } else {
                        MF_STRING
                    };
                    AppendMenuW(prof_menu, flags, id, w.as_ptr());
                }
                AppendMenuW(menu, MF_POPUP, prof_menu as usize, prof_lbl.as_ptr());
            }

            AppendMenuW(menu, MF_SEPARATOR, 0, null());
            AppendMenuW(menu, MF_STRING, ID_WEB_UI, ui_lbl.as_ptr());
            AppendMenuW(menu, MF_STRING, ID_PAIR, pair_lbl.as_ptr());
            AppendMenuW(menu, MF_STRING, ID_CONFIG, cfg_lbl.as_ptr());
            AppendMenuW(menu, MF_SEPARATOR, 0, null());
            AppendMenuW(menu, MF_STRING, ID_EXIT, exit_lbl.as_ptr());

            let mut pt = POINT { x: 0, y: 0 };
            GetCursorPos(&mut pt);
            SetForegroundWindow(hwnd);
            let cmd = TrackPopupMenu(
                menu,
                TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON | TPM_BOTTOMALIGN,
                pt.x,
                pt.y,
                0,
                hwnd,
                null(),
            ) as usize;
            DestroyMenu(menu);

            match cmd {
                ID_TOGGLE => {
                    let sm = Arc::clone(&ctx.sm);
                    ctx.rt.spawn(async move {
                        let _ = sm.toggle("tray_toggle").await;
                    });
                }
                ID_PROF_ADAPTIVE | ID_PROF_SAVER | ID_PROF_BALANCED | ID_PROF_PERF | ID_PROF_NONE => {
                    let prof = match cmd {
                        ID_PROF_ADAPTIVE => "adaptive",
                        ID_PROF_SAVER => "power-saver",
                        ID_PROF_BALANCED => "balanced",
                        ID_PROF_PERF => "performance",
                        _ => "none",
                    };
                    let _ = ctx.sm.set_power_profile(prof, "tray_profile");
                }
                ID_WEB_UI => open_web_ui(&ctx.ui_url),
                ID_PAIR => open_pair_console(),
                ID_CONFIG => open_config_file(),
                ID_EXIT => {
                    (ctx.on_exit)();
                    PostMessageW(hwnd, WM_CLOSE, 0, 0);
                }
                _ => {}
            }
        }
    }

    unsafe extern "system" fn wnd_proc(
        hwnd: HWND,
        msg: u32,
        wparam: WPARAM,
        lparam: LPARAM,
    ) -> LRESULT {
        if msg == WM_TRAYICON {
            let ev = (lparam & 0xFFFF) as u32;
            if ev == WM_RBUTTONUP {
                if let Ok(guard) = TRAY_CTX.lock() {
                    if let Some(ctx) = guard.as_ref() {
                        show_context_menu(hwnd, ctx);
                    }
                }
                return 0;
            } else if ev == WM_LBUTTONDBLCLK {
                if let Ok(guard) = TRAY_CTX.lock() {
                    if let Some(ctx) = guard.as_ref() {
                        open_web_ui(&ctx.ui_url);
                    }
                }
                return 0;
            }
        } else if msg == WM_UPDATE_TRAY {
            if let Ok(guard) = TRAY_CTX.lock() {
                if let Some(ctx) = guard.as_ref() {
                    apply_notify_icon(hwnd, NIM_MODIFY, ctx);
                }
            }
            return 0;
        } else if msg == WM_CLOSE {
            let mut nid: NOTIFYICONDATAW = std::mem::zeroed();
            nid.cbSize = std::mem::size_of::<NOTIFYICONDATAW>() as u32;
            nid.hWnd = hwnd;
            nid.uID = TRAY_UID;
            Shell_NotifyIconW(NIM_DELETE, &nid);
            DestroyWindow(hwnd);
            return 0;
        } else if msg == WM_DESTROY {
            PostQuitMessage(0);
            return 0;
        } else if let Ok(guard) = TRAY_CTX.lock() {
            if let Some(ctx) = guard.as_ref() {
                if ctx.taskbar_created_msg != 0 && msg == ctx.taskbar_created_msg {
                    apply_notify_icon(hwnd, NIM_ADD, ctx);
                    return 0;
                }
            }
        }
        DefWindowProcW(hwnd, msg, wparam, lparam)
    }

    pub fn start_windows_tray(
        sm: Arc<StateManager>,
        ui_url: String,
        on_exit: Arc<dyn Fn() + Send + Sync>,
    ) -> Option<Box<dyn FnOnce() + Send>> {
        let rt = tokio::runtime::Handle::current();
        let rt_sub = rt.clone();
        let mut state_rx = sm.subscribe();
        let mut tel_rx = sm.subscribe_telemetry();

        let (stop_tx, mut stop_rx) = tokio::sync::watch::channel(false);

        let handle = thread::spawn(move || unsafe {
            let hinst = GetModuleHandleW(null());
            let class_name = wide("AwayModeTrayWindow");
            let wc = WNDCLASSW {
                style: 0,
                lpfnWndProc: Some(wnd_proc),
                cbClsExtra: 0,
                cbWndExtra: 0,
                hInstance: hinst,
                hIcon: null_mut(),
                hCursor: null_mut(),
                hbrBackground: null_mut(),
                lpszMenuName: null(),
                lpszClassName: class_name.as_ptr(),
            };
            RegisterClassW(&wc);

            let title = wide("Away Mode Tray");
            let hwnd = CreateWindowExW(
                0,
                class_name.as_ptr(),
                title.as_ptr(),
                0,
                0,
                0,
                0,
                0,
                null_mut(),
                null_mut(),
                hinst,
                null(),
            );
            if hwnd.is_null() {
                warn!("Failed to create Windows tray message window");
                return;
            }
            TRAY_HWND.store(hwnd as isize, Ordering::SeqCst);

            let taskbar_msg = RegisterWindowMessageW(wide("TaskbarCreated").as_ptr());
            let icon_normal = load_ico(Mode::NORMAL, "normal");
            let icon_remote = load_ico(Mode::REMOTE, "remote");

            {
                let mut guard = TRAY_CTX.lock().unwrap();
                *guard = Some(TrayContext {
                    sm: Arc::clone(&sm),
                    rt,
                    ui_url,
                    on_exit,
                    icon_normal,
                    icon_remote,
                    taskbar_created_msg: taskbar_msg,
                });
                if let Some(ctx) = guard.as_ref() {
                    apply_notify_icon(hwnd, NIM_ADD, ctx);
                }
            }
            info!("Windows system tray icon started");

            let mut msg: MSG = std::mem::zeroed();
            while GetMessageW(&mut msg, null_mut(), 0, 0) > 0 {
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }

            TRAY_HWND.store(0, Ordering::SeqCst);
            if let Ok(mut guard) = TRAY_CTX.lock() {
                if let Some(ctx) = guard.take() {
                    if ctx.icon_normal != 0 {
                        DestroyIcon(ctx.icon_normal as HICON);
                    }
                    if ctx.icon_remote != 0 {
                        DestroyIcon(ctx.icon_remote as HICON);
                    }
                }
            }
        });

        rt_sub.spawn(async move {
            loop {
                tokio::select! {
                    _ = state_rx.recv() => {
                        let raw = TRAY_HWND.load(Ordering::SeqCst);
                        if raw != 0 {
                            unsafe { PostMessageW(raw as HWND, WM_UPDATE_TRAY, 0, 0); }
                        }
                    }
                    _ = tel_rx.recv() => {
                        let raw = TRAY_HWND.load(Ordering::SeqCst);
                        if raw != 0 {
                            unsafe { PostMessageW(raw as HWND, WM_UPDATE_TRAY, 0, 0); }
                        }
                    }
                    _ = stop_rx.changed() => {
                        if *stop_rx.borrow() { break; }
                    }
                }
            }
        });

        Some(Box::new(move || {
            let _ = stop_tx.send(true);
            let raw = TRAY_HWND.load(Ordering::SeqCst);
            if raw != 0 {
                unsafe {
                    PostMessageW(raw as HWND, WM_CLOSE, 0, 0);
                }
            }
            let _ = handle.join();
        }))
    }
}

#[cfg(target_os = "linux")]
mod linux_tray {
    use super::*;
    use std::collections::HashMap;
    use std::sync::atomic::{AtomicU32, Ordering};
    use tokio::sync::watch;
    use tracing::debug;
    use zbus::zvariant::{ObjectPath, OwnedValue, Str, Value as ZValue};
    use zbus::{interface, object_server::SignalContext, Connection};

    type MenuLayoutItem = (i32, HashMap<String, OwnedValue>, Vec<OwnedValue>);

    struct SniItem {
        sm: Arc<StateManager>,
        ui_url: String,
    }

    #[interface(name = "org.kde.StatusNotifierItem")]
    impl SniItem {
        #[zbus(property)]
        fn category(&self) -> &str {
            "SystemServices"
        }

        #[zbus(property)]
        fn id(&self) -> &str {
            "away-mode"
        }

        #[zbus(property)]
        fn title(&self) -> &str {
            "Away Mode"
        }

        #[zbus(property)]
        fn status(&self) -> &str {
            "Active"
        }

        #[zbus(property)]
        fn icon_name(&self) -> String {
            build_tray_view_model(&self.sm.status()).icon_name.to_string()
        }

        #[zbus(property)]
        fn x_ayatana_label(&self) -> String {
            build_tray_view_model(&self.sm.status()).panel_label
        }

        #[zbus(property)]
        fn menu(&self) -> ObjectPath<'static> {
            ObjectPath::from_static_str_unchecked("/MenuBar")
        }

        fn activate(&self, _x: i32, _y: i32) {
            open_web_ui(&self.ui_url);
        }

        #[zbus(signal)]
        async fn new_icon(ctx: &SignalContext<'_>) -> zbus::Result<()>;

        #[zbus(signal)]
        async fn new_status(ctx: &SignalContext<'_>, status: &str) -> zbus::Result<()>;

        #[zbus(signal)]
        async fn x_ayatana_new_label(
            ctx: &SignalContext<'_>,
            label: &str,
            guide: &str,
        ) -> zbus::Result<()>;
    }

    struct DbusMenu {
        sm: Arc<StateManager>,
        ui_url: String,
        on_exit: Arc<dyn Fn() + Send + Sync>,
        revision: AtomicU32,
    }

    fn ov_str(s: &str) -> OwnedValue {
        OwnedValue::from(Str::from(s.to_string()))
    }

    fn ov_bool(b: bool) -> OwnedValue {
        OwnedValue::from(b)
    }

    fn ov_i32(v: i32) -> OwnedValue {
        OwnedValue::from(v)
    }

    fn item_val(id: i32, props: HashMap<String, OwnedValue>, children: Vec<OwnedValue>) -> OwnedValue {
        OwnedValue::try_from(ZValue::from((id, props, children))).unwrap()
    }

    fn make_label_item(id: i32, label: &str, enabled: bool) -> OwnedValue {
        let mut p = HashMap::new();
        p.insert("label".into(), ov_str(label));
        p.insert("enabled".into(), ov_bool(enabled));
        p.insert("visible".into(), ov_bool(true));
        item_val(id, p, vec![])
    }

    fn make_sep(id: i32) -> OwnedValue {
        let mut p = HashMap::new();
        p.insert("type".into(), ov_str("separator"));
        p.insert("visible".into(), ov_bool(true));
        item_val(id, p, vec![])
    }

    fn make_radio_item(id: i32, label: &str, checked: bool) -> OwnedValue {
        let mut p = HashMap::new();
        p.insert("label".into(), ov_str(label));
        p.insert("toggle-type".into(), ov_str("radio"));
        p.insert("toggle-state".into(), ov_i32(if checked { 1 } else { 0 }));
        p.insert("enabled".into(), ov_bool(true));
        p.insert("visible".into(), ov_bool(true));
        item_val(id, p, vec![])
    }

    #[interface(name = "com.canonical.dbusmenu")]
    impl DbusMenu {
        #[zbus(property)]
        fn version(&self) -> u32 {
            3
        }

        #[zbus(property)]
        fn status(&self) -> &str {
            "normal"
        }

        fn get_layout(
            &self,
            _parent_id: i32,
            _recursion_depth: i32,
            _property_names: Vec<String>,
        ) -> (u32, MenuLayoutItem) {
            let vm = build_tray_view_model(&self.sm.status());
            let prof_children = vec![
                make_radio_item(101, "자동 (Adaptive)", vm.profile_mode == "adaptive"),
                make_radio_item(102, "절전 (Power Saver)", vm.profile_mode == "power-saver"),
                make_radio_item(103, "균형 (Balanced)", vm.profile_mode == "balanced"),
                make_radio_item(104, "고성능 (Performance)", vm.profile_mode == "performance"),
                make_radio_item(105, "변경 안 함 (None)", vm.profile_mode == "none"),
            ];
            let mut prof_props = HashMap::new();
            prof_props.insert("label".into(), ov_str("원격 전력 프로필"));
            prof_props.insert("children-display".into(), ov_str("submenu"));
            prof_props.insert("enabled".into(), ov_bool(true));
            prof_props.insert("visible".into(), ov_bool(true));

            let children = vec![
                make_label_item(1, &vm.header_label, false),
                make_label_item(2, &vm.telemetry_label, false),
                make_sep(3),
                make_label_item(4, &vm.toggle_label, true),
                item_val(5, prof_props, prof_children),
                make_sep(6),
                make_label_item(7, "웹 제어판 열기...", true),
                make_label_item(8, "기기 연결 (QR 페어링)...", true),
                make_label_item(9, "설정 파일 열기 (config.toml)", true),
                make_sep(10),
                make_label_item(11, "종료", true),
            ];

            let mut root_props = HashMap::new();
            root_props.insert("children-display".into(), ov_str("submenu"));
            let rev = self.revision.load(Ordering::Relaxed);
            (rev, (0, root_props, children))
        }

        fn about_to_show(&self, _id: i32) -> bool {
            self.revision.fetch_add(1, Ordering::Relaxed);
            true
        }

        async fn event(&self, id: i32, event_id: String, _data: OwnedValue, _timestamp: u32) {
            if event_id != "clicked" {
                return;
            }
            match id {
                4 => {
                    let _ = self.sm.toggle("tray_toggle").await;
                }
                101 => {
                    let _ = self.sm.set_power_profile("adaptive", "tray_profile");
                }
                102 => {
                    let _ = self.sm.set_power_profile("power-saver", "tray_profile");
                }
                103 => {
                    let _ = self.sm.set_power_profile("balanced", "tray_profile");
                }
                104 => {
                    let _ = self.sm.set_power_profile("performance", "tray_profile");
                }
                105 => {
                    let _ = self.sm.set_power_profile("none", "tray_profile");
                }
                7 => open_web_ui(&self.ui_url),
                8 => open_pair_console(),
                9 => open_config_file(),
                11 => (self.on_exit)(),
                _ => {}
            }
        }

        #[zbus(signal)]
        async fn layout_updated(ctx: &SignalContext<'_>, revision: u32, parent: i32) -> zbus::Result<()>;
    }

    pub fn start_linux_tray(
        sm: Arc<StateManager>,
        ui_url: String,
        on_exit: Arc<dyn Fn() + Send + Sync>,
    ) -> Option<Box<dyn FnOnce() + Send>> {
        let (stop_tx, mut stop_rx) = watch::channel(false);
        let mut state_rx = sm.subscribe();
        let mut tel_rx = sm.subscribe_telemetry();

        tokio::spawn(async move {
            let conn = match Connection::session().await {
                Ok(c) => c,
                Err(e) => {
                    debug!("Linux tray skipped (no session D-Bus): {}", e);
                    return;
                }
            };
            let sni = SniItem {
                sm: Arc::clone(&sm),
                ui_url: ui_url.clone(),
            };
            let menu = DbusMenu {
                sm: Arc::clone(&sm),
                ui_url,
                on_exit,
                revision: AtomicU32::new(1),
            };
            if conn.object_server().at("/StatusNotifierItem", sni).await.is_err()
                || conn.object_server().at("/MenuBar", menu).await.is_err()
            {
                debug!("Linux tray skipped (failed to register D-Bus objects)");
                return;
            }
            let bus_name = format!("org.kde.StatusNotifierItem-{}-1", std::process::id());
            let _ = conn.request_name(bus_name.as_str()).await;

            if let Ok(proxy) = zbus::Proxy::new(
                &conn,
                "org.kde.StatusNotifierWatcher",
                "/StatusNotifierWatcher",
                "org.kde.StatusNotifierWatcher",
            )
            .await
            {
                let _: Result<(), _> = proxy
                    .call("RegisterStatusNotifierItem", &("/StatusNotifierItem",))
                    .await;
                info!("Linux StatusNotifierItem tray registered ({})", bus_name);
            } else {
                debug!("StatusNotifierWatcher not available; tray idle");
            }

            let mut rev = 2u32;
            loop {
                tokio::select! {
                    _ = state_rx.recv() => {
                        let vm = build_tray_view_model(&sm.status());
                        if let Ok(iface) = conn.object_server().interface::<_, SniItem>("/StatusNotifierItem").await {
                            let ctx = iface.signal_context();
                            let _ = SniItem::new_icon(ctx).await;
                            let _ = SniItem::new_status(ctx, "Active").await;
                            let _ = SniItem::x_ayatana_new_label(ctx, &vm.panel_label, "모니터 OFF").await;
                        }
                        if let Ok(iface) = conn.object_server().interface::<_, DbusMenu>("/MenuBar").await {
                            let _ = DbusMenu::layout_updated(iface.signal_context(), rev, 0).await;
                            rev = rev.wrapping_add(1);
                        }
                    }
                    _ = tel_rx.recv() => {
                        if let Ok(iface) = conn.object_server().interface::<_, DbusMenu>("/MenuBar").await {
                            let _ = DbusMenu::layout_updated(iface.signal_context(), rev, 0).await;
                            rev = rev.wrapping_add(1);
                        }
                    }
                    _ = stop_rx.changed() => {
                        if *stop_rx.borrow() { break; }
                    }
                }
            }
        });

        Some(Box::new(move || {
            let _ = stop_tx.send(true);
        }))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn tray_view_model_formats_normal_and_remote_modes() {
        let normal_status = json!({
            "mode": "NORMAL",
            "power": {
                "total_power_w": 21.9,
                "cpu_power_w": 18.9,
                "gpu_power_w": 3.0,
                "profile": "balanced",
                "profile_mode": "adaptive",
                "stats": { "history": { "today": { "saved_wh": 12.5, "saved_won": 3.0 } } }
            }
        });
        let vm = build_tray_view_model(&normal_status);
        assert_eq!(vm.mode, Mode::NORMAL);
        assert!(vm.header_label.contains("모니터 ON"));
        assert!(vm.toggle_label.contains("모니터 끄기"));
        assert!(vm.telemetry_label.contains("21.9W"));
        assert!(vm.tooltip.contains("12.5Wh"));

        let remote_status = json!({
            "mode": "REMOTE",
            "power": { "profile_mode": "power-saver" }
        });
        let rvm = build_tray_view_model(&remote_status);
        assert_eq!(rvm.mode, Mode::REMOTE);
        assert!(rvm.header_label.contains("모니터 OFF"));
        assert!(rvm.toggle_label.contains("모니터 켜기"));
        assert!(rvm.telemetry_label.contains("절전"));
    }

    #[test]
    fn monitor_ico_bytes_valid_header_and_distinct_by_mode() {
        let on_ico = build_monitor_ico_bytes(Mode::NORMAL);
        let off_ico = build_monitor_ico_bytes(Mode::REMOTE);
        assert_eq!(&on_ico[0..6], &[0, 0, 1, 0, 1, 0]);
        assert_eq!(on_ico[6], 32);
        assert_eq!(on_ico[7], 32);
        assert_eq!(on_ico.len(), off_ico.len());
        assert_ne!(on_ico, off_ico);
    }
}

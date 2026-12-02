"""GTK 3 Settings & Control GUI for away-mode."""

from __future__ import annotations

import logging
import secrets
import webbrowser
from pathlib import Path

from away_mode.autostart import (
    is_autostart_enabled,
    is_service_active,
    restart_service,
    set_autostart_enabled,
    start_service,
)
from away_mode.config import Config, default_socket_path, load_config, save_config
from away_mode.power import is_rapl_readable
from away_mode.server import send_unix_command
from away_mode.state import Mode
from away_mode.tray import presentation_for_mode

logger = logging.getLogger(__name__)


def launch_gui(config_path: Path) -> int:
    """Launch the GTK 3 Settings & Control window."""
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
    except Exception as exc:
        print(f"Cannot launch GUI (GTK 3.0 unavailable): {exc}")
        return 1

    cfg = load_config(config_path)
    sock_path = Path(cfg.server.socket_path) if cfg.server.socket_path else default_socket_path()

    win = Gtk.Window(title="Away Mode 설정")
    win.set_default_size(480, 560)
    win.set_border_width(14)
    win.set_position(Gtk.WindowPosition.CENTER)

    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    win.add(root)

    # --- Section 1: Status & Quick Control ---
    status_frame = Gtk.Frame(label=" 현재 상태 및 제어 ")
    status_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    status_box.set_border_width(10)
    status_frame.add(status_box)

    status_label = Gtk.Label(xalign=0)
    toggle_btn = Gtk.Button(label="모니터 켜기 / 끄기")
    status_box.pack_start(status_label, True, True, 0)
    status_box.pack_end(toggle_btn, False, False, 0)
    root.pack_start(status_frame, False, False, 0)

    def refresh_status() -> None:
        if sock_path.exists():
            try:
                st = send_unix_command(sock_path, "status")
                if st.get("mode") not in (Mode.NORMAL, Mode.REMOTE):
                    status_label.set_text("모니터 상태 확인 중")
                    toggle_btn.set_sensitive(False)
                    return
                display = presentation_for_mode(Mode(st["mode"]))
                power_info = st.get("power") if isinstance(st.get("power"), dict) else None
                power_line = ""
                if power_info:
                    parts: list[str] = []
                    if "total_power_w" in power_info:
                        parts.append(f"본체 {power_info['total_power_w']}W")
                    elif "gpu_power_w" in power_info:
                        parts.append(f"GPU {power_info['gpu_power_w']}W")
                    if "cpu_temp_c" in power_info:
                        parts.append(f"CPU {power_info['cpu_temp_c']}°C")
                    if "profile" in power_info:
                        parts.append(str(power_info["profile"]))
                    if parts:
                        power_line = "\n<small>" + " · ".join(parts) + "</small>"
                status_label.set_markup(f"데몬: <b>실행 중</b>  |  <b>{display.panel_label}</b>{power_line}")
                toggle_btn.set_sensitive(True)
                toggle_btn.set_label(display.toggle_text)
                return
            except OSError:
                pass
        running = is_service_active()
        if running:
            status_label.set_markup("데몬: <b>실행 중</b> (소켓 대기)")
            toggle_btn.set_sensitive(False)
        else:
            status_label.set_markup("데몬: <b>중지됨</b>")
            toggle_btn.set_sensitive(True)
            toggle_btn.set_label("데몬 시작")

    def on_toggle_clicked(_btn) -> None:
        if sock_path.exists():
            try:
                send_unix_command(sock_path, "toggle", reason="gui")
            except OSError as exc:
                logger.warning("Toggle via socket failed: %s", exc)
        else:
            start_service()
        refresh_status()

    toggle_btn.connect("clicked", on_toggle_clicked)

    # --- Section 2: Autostart & Tray ---
    sys_frame = Gtk.Frame(label=" 시스템 및 시작 옵션 ")
    sys_grid = Gtk.Grid(column_spacing=12, row_spacing=8)
    sys_grid.set_border_width(10)
    sys_frame.add(sys_grid)

    autostart_switch = Gtk.Switch(active=is_autostart_enabled(), halign=Gtk.Align.END)
    tray_switch = Gtk.Switch(active=cfg.tray.enabled, halign=Gtk.Align.END)
    sleep_switch = Gtk.Switch(active=cfg.power.inhibit_sleep, halign=Gtk.Align.END)
    profile_combo = Gtk.ComboBoxText()
    profile_options = [
        ("adaptive", "자동 (유휴 시 절전 · 부하 시 부스트)"),
        ("power-saver", "절전 고정 (power-saver)"),
        ("balanced", "균형 고정 (balanced)"),
        ("performance", "고성능 고정 (performance)"),
        ("none", "변경 안 함 (none)"),
    ]
    for key, label in profile_options:
        profile_combo.append(key, label)
    profile_combo.set_active_id(cfg.power.remote_power_profile or "adaptive")
    if profile_combo.get_active_id() is None:
        profile_combo.set_active_id("adaptive")
    rapl_status = "CPU RAPL: 읽기 가능" if is_rapl_readable() else "CPU RAPL: 권한 필요 (GPU만 실측)"
    rapl_label = Gtk.Label(label=rapl_status, xalign=0)

    sys_grid.attach(Gtk.Label(label="컴퓨터 시작 시 자동 실행", xalign=0), 0, 0, 1, 1)
    sys_grid.attach(autostart_switch, 1, 0, 1, 1)
    sys_grid.attach(Gtk.Label(label="우분투 상단 상태창 아이콘 표시", xalign=0), 0, 1, 1, 1)
    sys_grid.attach(tray_switch, 1, 1, 1, 1)
    sys_grid.attach(Gtk.Label(label="모니터를 끄면 PC 절전 방지", xalign=0), 0, 2, 1, 1)
    sys_grid.attach(sleep_switch, 1, 2, 1, 1)
    sys_grid.attach(Gtk.Label(label="원격 모드 전력 프로필", xalign=0), 0, 3, 1, 1)
    sys_grid.attach(profile_combo, 1, 3, 1, 1)
    sys_grid.attach(Gtk.Label(label="전력 실측 센서 상태", xalign=0), 0, 4, 1, 1)
    sys_grid.attach(rapl_label, 1, 4, 1, 1)
    sys_grid.set_column_homogeneous(False)
    root.pack_start(sys_frame, False, False, 0)

    # --- Section 3: Display ---
    disp_frame = Gtk.Frame(label=" 디스플레이 설정 ")
    disp_grid = Gtk.Grid(column_spacing=10, row_spacing=8)
    disp_grid.set_border_width(10)
    disp_frame.add(disp_grid)

    virt_conn_entry = Gtk.Entry(text=cfg.display.virtual_connector, hexpand=True)
    virt_mode_entry = Gtk.Entry(text=cfg.display.virtual_mode, hexpand=True)
    phys_conn_entry = Gtk.Entry(text=cfg.display.physical_connector, hexpand=True)
    phys_conn_entry.set_placeholder_text("비워두면 자동 감지 (예: DP-1)")

    disp_grid.attach(Gtk.Label(label="가상 디스플레이", xalign=0), 0, 0, 1, 1)
    disp_grid.attach(virt_conn_entry, 1, 0, 1, 1)
    disp_grid.attach(Gtk.Label(label="가상 해상도/주사율", xalign=0), 0, 1, 1, 1)
    disp_grid.attach(virt_mode_entry, 1, 1, 1, 1)
    disp_grid.attach(Gtk.Label(label="물리 모니터 (선택)", xalign=0), 0, 2, 1, 1)
    disp_grid.attach(phys_conn_entry, 1, 2, 1, 1)
    root.pack_start(disp_frame, False, False, 0)

    # --- Section 4: Failsafe ---
    fs_frame = Gtk.Frame(label=" 물리 입력 비상 복구 (Failsafe) ")
    fs_grid = Gtk.Grid(column_spacing=10, row_spacing=8)
    fs_grid.set_border_width(10)
    fs_frame.add(fs_grid)

    fs_enabled_switch = Gtk.Switch(active=cfg.failsafe.enabled, halign=Gtk.Align.END)
    fs_kb_switch = Gtk.Switch(active=cfg.failsafe.keyboard_shortcut_enabled, halign=Gtk.Align.END)
    fs_clicks_spin = Gtk.SpinButton.new_with_range(2, 20, 1)
    fs_clicks_spin.set_value(cfg.failsafe.right_click_count)
    fs_esc_spin = Gtk.SpinButton.new_with_range(2, 10, 1)
    fs_esc_spin.set_value(cfg.failsafe.esc_press_count)
    fs_window_spin = Gtk.SpinButton.new_with_range(0.5, 10.0, 0.5)
    fs_window_spin.set_digits(1)
    fs_window_spin.set_value(cfg.failsafe.time_window_sec)

    fs_grid.attach(Gtk.Label(label="비상 복구 감시 활성화", xalign=0), 0, 0, 1, 1)
    fs_grid.attach(fs_enabled_switch, 1, 0, 1, 1)
    fs_grid.attach(Gtk.Label(label="마우스 우클릭 횟수", xalign=0), 0, 1, 1, 1)
    fs_grid.attach(fs_clicks_spin, 1, 1, 1, 1)
    fs_grid.attach(Gtk.Label(label="키보드 ESC 연타 횟수", xalign=0), 0, 2, 1, 1)
    fs_grid.attach(fs_esc_spin, 1, 2, 1, 1)
    fs_grid.attach(Gtk.Label(label="감지 시간 창 (초)", xalign=0), 0, 3, 1, 1)
    fs_grid.attach(fs_window_spin, 1, 3, 1, 1)
    fs_grid.attach(Gtk.Label(label="키보드 단축키 (Ctrl+Alt+M)", xalign=0), 0, 4, 1, 1)
    fs_grid.attach(fs_kb_switch, 1, 4, 1, 1)
    root.pack_start(fs_frame, False, False, 0)

    # --- Section 5: Relay & Webhook ---
    srv_frame = Gtk.Frame(label=" 릴레이 / Webhook 원격 API ")
    srv_grid = Gtk.Grid(column_spacing=10, row_spacing=8)
    srv_grid.set_border_width(10)
    srv_frame.add(srv_grid)

    relay_entry = Gtk.Entry(text=cfg.relay.url, hexpand=True)
    relay_entry.set_placeholder_text("https://away-mode-relay.<subdomain>.workers.dev")
    pair_btn = Gtk.Button(label="QR / 페어링 코드")
    pair_btn.connect("clicked", lambda _b: launch_pair_gui(config_path, relay_entry.get_text().strip(), parent=win))

    relay_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    relay_row.pack_start(relay_entry, True, True, 0)
    relay_row.pack_end(pair_btn, False, False, 0)

    host_entry = Gtk.Entry(text=cfg.server.host, hexpand=True)
    port_spin = Gtk.SpinButton.new_with_range(1024, 65535, 1)
    port_spin.set_value(cfg.server.port)
    token_entry = Gtk.Entry(text=cfg.server.token, hexpand=True)
    token_entry.set_visibility(False)

    eye_btn = Gtk.ToggleButton(label="👁")
    eye_btn.set_tooltip_text("토큰 보기 / 숨기기")
    eye_btn.connect("toggled", lambda btn: token_entry.set_visibility(btn.get_active()))

    copy_btn = Gtk.Button(label="복사")

    def on_copy_token(_btn) -> None:
        from gi.repository import Gdk

        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        cb.set_text(token_entry.get_text(), -1)
        msg_label.set_text("X-Token이 클립보드에 복사되었습니다.")

    copy_btn.connect("clicked", on_copy_token)

    regen_btn = Gtk.Button(label="재발급")

    def on_regen_token(_btn) -> None:
        token_entry.set_text(secrets.token_urlsafe(32))
        eye_btn.set_active(True)

    regen_btn.connect("clicked", on_regen_token)

    token_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    token_row.pack_start(token_entry, True, True, 0)
    token_row.pack_start(eye_btn, False, False, 0)
    token_row.pack_start(copy_btn, False, False, 0)
    token_row.pack_end(regen_btn, False, False, 0)

    srv_grid.attach(Gtk.Label(label="릴레이 URL", xalign=0), 0, 0, 1, 1)
    srv_grid.attach(relay_row, 1, 0, 1, 1)
    srv_grid.attach(Gtk.Label(label="로컬 바인드 IP", xalign=0), 0, 1, 1, 1)
    srv_grid.attach(host_entry, 1, 1, 1, 1)
    srv_grid.attach(Gtk.Label(label="로컬 포트", xalign=0), 0, 2, 1, 1)
    srv_grid.attach(port_spin, 1, 2, 1, 1)
    srv_grid.attach(Gtk.Label(label="Webhook X-Token", xalign=0), 0, 3, 1, 1)
    srv_grid.attach(token_row, 1, 3, 1, 1)
    root.pack_start(srv_frame, False, False, 0)

    # --- Bottom Buttons & Feedback ---
    msg_label = Gtk.Label(xalign=0)
    btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    help_btn = Gtk.Button(label="도움말 (GitHub)")
    help_btn.connect("clicked", lambda _b: webbrowser.open("https://github.com/acee90/away-mode#readme"))
    save_btn = Gtk.Button(label="설정 저장 및 적용")
    save_btn.get_style_context().add_class("suggested-action")
    close_btn = Gtk.Button(label="닫기")
    close_btn.connect("clicked", lambda _b: Gtk.main_quit())

    def on_save_clicked(_btn) -> None:
        new_cfg = Config(
            display=cfg.display,
            power=cfg.power,
            failsafe=cfg.failsafe,
            server=cfg.server,
            tray=cfg.tray,
            relay=cfg.relay,
        )
        new_cfg.display.virtual_connector = virt_conn_entry.get_text().strip() or "Virtual-1"
        new_cfg.display.virtual_mode = virt_mode_entry.get_text().strip() or "1920x1080@60.000"
        new_cfg.display.physical_connector = phys_conn_entry.get_text().strip()
        new_cfg.power.inhibit_sleep = sleep_switch.get_active()
        new_cfg.power.remote_power_profile = profile_combo.get_active_id() or "adaptive"
        new_cfg.failsafe.enabled = fs_enabled_switch.get_active()
        new_cfg.failsafe.right_click_count = int(fs_clicks_spin.get_value())
        new_cfg.failsafe.esc_press_count = int(fs_esc_spin.get_value())
        new_cfg.failsafe.time_window_sec = float(fs_window_spin.get_value())
        new_cfg.failsafe.keyboard_shortcut_enabled = fs_kb_switch.get_active()
        new_cfg.relay.url = relay_entry.get_text().strip()
        new_cfg.server.host = host_entry.get_text().strip() or "127.0.0.1"
        new_cfg.server.port = int(port_spin.get_value())
        new_cfg.server.token = token_entry.get_text().strip()
        new_cfg.tray.enabled = tray_switch.get_active()

        save_config(new_cfg, config_path)
        ok_auto, auto_msg = set_autostart_enabled(autostart_switch.get_active())
        if is_service_active():
            ok_rst, rst_msg = restart_service()
            status_note = "저장 및 데몬 재시작 완료" if ok_rst else f"저장됨 (재시작 실패: {rst_msg})"
        else:
            status_note = "저장 완료"

        if not ok_auto:
            status_note += f" / 자동시작 설정 오류: {auto_msg}"
        msg_label.set_text(status_note)
        refresh_status()

    save_btn.connect("clicked", on_save_clicked)
    btn_row.pack_start(help_btn, False, False, 0)
    btn_row.pack_start(msg_label, True, True, 0)
    btn_row.pack_end(save_btn, False, False, 0)
    btn_row.pack_end(close_btn, False, False, 0)
    root.pack_end(btn_row, False, False, 0)

    refresh_status()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
    return 0


def launch_pair_gui(config_path: Path, relay_url: str = "", parent: object | None = None) -> int:
    """Open a GTK window displaying the QR code and 6-digit pairing code."""
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
    except Exception as exc:
        print(f"Cannot launch pairing GUI: {exc}")
        return 1

    from away_mode.qr import encode_qr_matrix
    from away_mode.relay import load_or_create_identity, request_pairing_code

    cfg = load_config(config_path)
    target_relay = (relay_url or cfg.relay.url).strip()

    dlg = Gtk.Window(title="Away Mode 기기 연결 (QR / 페어링 코드)")
    dlg.set_default_size(360, 460)
    dlg.set_border_width(16)
    dlg.set_position(Gtk.WindowPosition.CENTER)
    if parent is not None:
        dlg.set_transient_for(parent)  # type: ignore[arg-type]

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    dlg.add(box)

    if not target_relay:
        err_lbl = Gtk.Label(label="릴레이 URL이 설정되지 않았습니다.\n설정 창에서 릴레이 URL을 먼저 입력하세요.")
        err_lbl.set_justify(Gtk.Justification.CENTER)
        box.pack_start(err_lbl, True, True, 0)
        ok_btn = Gtk.Button(label="닫기")
        ok_btn.connect("clicked", lambda _b: dlg.destroy() if parent else Gtk.main_quit())
        box.pack_end(ok_btn, False, False, 0)
        dlg.show_all()
        if parent is None:
            dlg.connect("destroy", Gtk.main_quit)
            Gtk.main()
        return 1

    ident = load_or_create_identity()
    try:
        res = request_pairing_code(target_relay, ident)
        code = res["code"]
        pair_url = res["pair_url"]
        matrix = encode_qr_matrix(pair_url)
    except Exception as exc:
        err_lbl = Gtk.Label(label=f"페어링 코드 발급 실패:\n{exc}")
        err_lbl.set_line_wrap(True)
        box.pack_start(err_lbl, True, True, 0)
        ok_btn = Gtk.Button(label="닫기")
        ok_btn.connect("clicked", lambda _b: dlg.destroy() if parent else Gtk.main_quit())
        box.pack_end(ok_btn, False, False, 0)
        dlg.show_all()
        if parent is None:
            dlg.connect("destroy", Gtk.main_quit)
            Gtk.main()
        return 1

    title_lbl = Gtk.Label()
    title_lbl.set_markup("<b>iPhone 앱에서 QR을 스캔하거나 웹으로 연 뒤\n아래 6자리 코드를 입력하세요</b>")
    box.pack_start(title_lbl, False, False, 0)

    drawing = Gtk.DrawingArea()
    drawing.set_size_request(240, 240)

    def on_draw(_widget, cr) -> bool:
        alloc = drawing.get_allocation()
        side = min(alloc.width, alloc.height)
        n = len(matrix)
        border = 4
        cell = side / (n + border * 2)
        cr.set_source_rgb(1, 1, 1)
        cr.rectangle(0, 0, alloc.width, alloc.height)
        cr.fill()
        ox = (alloc.width - side) / 2
        oy = (alloc.height - side) / 2
        cr.set_source_rgb(0.06, 0.09, 0.16)
        for r in range(n):
            for c in range(n):
                if matrix[r][c]:
                    cr.rectangle(ox + (c + border) * cell, oy + (r + border) * cell, cell + 0.3, cell + 0.3)
        cr.fill()
        return False

    drawing.connect("draw", on_draw)
    box.pack_start(drawing, True, True, 0)

    code_lbl = Gtk.Label()
    code_lbl.set_markup(f'<span size="xx-large" weight="bold">{code}</span>')
    code_lbl.set_selectable(True)
    box.pack_start(code_lbl, False, False, 0)

    url_lbl = Gtk.Label(label=f"URL: {pair_url}\n(유효시간 5분)")
    url_lbl.set_justify(Gtk.Justification.CENTER)
    url_lbl.set_selectable(True)
    url_lbl.set_line_wrap(True)
    box.pack_start(url_lbl, False, False, 0)

    close_btn = Gtk.Button(label="닫기")
    close_btn.connect("clicked", lambda _b: dlg.destroy() if parent else Gtk.main_quit())
    box.pack_end(close_btn, False, False, 0)

    dlg.show_all()
    if parent is None:
        dlg.connect("destroy", Gtk.main_quit)
        Gtk.main()
    return 0

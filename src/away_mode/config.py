"""Configuration management for away-mode."""

from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

if sys.platform == "win32":
    DEFAULT_CONFIG_PATH = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "away-mode" / "config.toml"
else:
    DEFAULT_CONFIG_PATH = Path.home() / ".config" / "away-mode" / "config.toml"


def default_socket_path() -> Path:
    """Return the per-user Unix domain socket path (POSIX only)."""
    if sys.platform == "win32":
        return Path(os.environ.get("TEMP", Path.home())) / "away-mode.sock"
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    runtime_path = Path(runtime_dir)
    if runtime_path.is_dir():
        return runtime_path / "away-mode.sock"
    return Path(f"/tmp/away-mode-{os.getuid()}.sock")

DEFAULT_ALLOWED_CIDRS = [
    "127.0.0.0/8",
    "::1/128",
    "100.64.0.0/10",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
]


@dataclass
class DisplayConfig:
    backend: str = "auto"
    physical_connector: str = ""
    physical_mode: str = ""
    virtual_connector: str = "Virtual-1"
    virtual_mode: str = "1920x1080@60.000"


@dataclass
class PowerConfig:
    inhibit_sleep: bool = True
    manage_gnome_power: bool = True
    remote_power_profile: str = "adaptive"  # "adaptive", "power-saver", "balanced", "none"
    adaptive_boost_profile: str = "balanced"
    adaptive_cpu_high_percent: float = 40.0
    adaptive_cpu_low_percent: float = 15.0
    adaptive_boost_hold_sec: float = 10.0
    adaptive_cooldown_sec: float = 60.0
    adaptive_poll_sec: float = 5.0


@dataclass
class FailsafeConfig:
    enabled: bool = True
    right_click_count: int = 5
    esc_press_count: int = 3
    time_window_sec: float = 2.5
    keyboard_shortcut_enabled: bool = True
    device_rescan_sec: float = 3.0


@dataclass
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8765
    token: str = ""
    socket_path: str = ""
    allowed_cidrs: list[str] = field(default_factory=lambda: list(DEFAULT_ALLOWED_CIDRS))


@dataclass
class TrayConfig:
    enabled: bool = True


@dataclass
class RelayConfig:
    url: str = ""


@dataclass
class Config:
    display: DisplayConfig = field(default_factory=DisplayConfig)
    power: PowerConfig = field(default_factory=PowerConfig)
    failsafe: FailsafeConfig = field(default_factory=FailsafeConfig)
    server: ServerConfig = field(default_factory=ServerConfig)
    tray: TrayConfig = field(default_factory=TrayConfig)
    relay: RelayConfig = field(default_factory=RelayConfig)


def _merge_dataclass(cls, data: dict):
    valid_fields = {f for f in cls.__dataclass_fields__}
    filtered = {k: v for k, v in data.items() if k in valid_fields}
    return cls(**filtered)


def load_config(path: str | Path | None = None) -> Config:
    """Load configuration from TOML file, falling back to defaults."""
    cfg_path = Path(path) if path else Path(os.environ.get("AWAY_MODE_CONFIG", DEFAULT_CONFIG_PATH))
    if not cfg_path.exists():
        return Config()

    with cfg_path.open("rb") as f:
        raw = tomllib.load(f)

    return Config(
        display=_merge_dataclass(DisplayConfig, raw.get("display", {})),
        power=_merge_dataclass(PowerConfig, raw.get("power", {})),
        failsafe=_merge_dataclass(FailsafeConfig, raw.get("failsafe", {})),
        server=_merge_dataclass(ServerConfig, raw.get("server", {})),
        tray=_merge_dataclass(TrayConfig, raw.get("tray", {})),
        relay=_merge_dataclass(RelayConfig, raw.get("relay", {})),
    )


def _toml_str(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _toml_bool(value: bool) -> str:
    return "true" if value else "false"


def save_config(cfg: Config, path: str | Path | None = None) -> Path:
    """Persist configuration to TOML file."""
    cfg_path = Path(path) if path else Path(os.environ.get("AWAY_MODE_CONFIG", DEFAULT_CONFIG_PATH))
    cfg_path.parent.mkdir(parents=True, exist_ok=True)

    cidrs_lines = ",\n".join(f"    {_toml_str(c)}" for c in cfg.server.allowed_cidrs)
    content = (
        "# away-mode configuration\n\n"
        "[display]\n"
        f"backend = {_toml_str(cfg.display.backend)}\n"
        f"physical_connector = {_toml_str(cfg.display.physical_connector)}\n"
        f"physical_mode = {_toml_str(cfg.display.physical_mode)}\n"
        f"virtual_connector = {_toml_str(cfg.display.virtual_connector)}\n"
        f"virtual_mode = {_toml_str(cfg.display.virtual_mode)}\n\n"
        "[power]\n"
        f"inhibit_sleep = {_toml_bool(cfg.power.inhibit_sleep)}\n"
        f"manage_gnome_power = {_toml_bool(cfg.power.manage_gnome_power)}\n"
        f"remote_power_profile = {_toml_str(cfg.power.remote_power_profile)}\n"
        f"adaptive_boost_profile = {_toml_str(cfg.power.adaptive_boost_profile)}\n"
        f"adaptive_cpu_high_percent = {float(cfg.power.adaptive_cpu_high_percent)}\n"
        f"adaptive_cpu_low_percent = {float(cfg.power.adaptive_cpu_low_percent)}\n"
        f"adaptive_boost_hold_sec = {float(cfg.power.adaptive_boost_hold_sec)}\n"
        f"adaptive_cooldown_sec = {float(cfg.power.adaptive_cooldown_sec)}\n"
        f"adaptive_poll_sec = {float(cfg.power.adaptive_poll_sec)}\n\n"
        "[failsafe]\n"
        f"enabled = {_toml_bool(cfg.failsafe.enabled)}\n"
        f"right_click_count = {int(cfg.failsafe.right_click_count)}\n"
        f"esc_press_count = {int(cfg.failsafe.esc_press_count)}\n"
        f"time_window_sec = {float(cfg.failsafe.time_window_sec)}\n"
        f"keyboard_shortcut_enabled = {_toml_bool(cfg.failsafe.keyboard_shortcut_enabled)}\n"
        f"device_rescan_sec = {float(cfg.failsafe.device_rescan_sec)}\n\n"
        "[server]\n"
        f"host = {_toml_str(cfg.server.host)}\n"
        f"port = {int(cfg.server.port)}\n"
        f"token = {_toml_str(cfg.server.token)}\n"
        "allowed_cidrs = [\n"
        f"{cidrs_lines}\n"
        "]\n\n"
        "[tray]\n"
        f"enabled = {_toml_bool(cfg.tray.enabled)}\n\n"
        "[relay]\n"
        f"url = {_toml_str(cfg.relay.url)}\n"
    )
    cfg_path.write_text(content, encoding="utf-8")
    cfg_path.chmod(0o600)
    return cfg_path

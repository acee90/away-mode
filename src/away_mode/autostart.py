"""systemd --user service & autostart helpers."""

from __future__ import annotations

import subprocess

SERVICE_NAME = "away-mode.service"


def _run_systemctl(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["systemctl", "--user", *args],
        capture_output=True,
        text=True,
        check=False,
    )


def is_autostart_enabled(service: str = SERVICE_NAME) -> bool:
    """Return True if the systemd --user service is enabled for autostart."""
    proc = _run_systemctl(["is-enabled", service])
    return proc.returncode == 0 and proc.stdout.strip() == "enabled"


def set_autostart_enabled(enabled: bool, service: str = SERVICE_NAME) -> tuple[bool, str]:
    """Enable or disable systemd --user autostart."""
    action = "enable" if enabled else "disable"
    proc = _run_systemctl([action, service])
    if proc.returncode != 0:
        return False, proc.stderr.strip() or proc.stdout.strip() or f"systemctl {action} failed"
    return True, proc.stdout.strip() or f"autostart {action}d"


def is_service_active(service: str = SERVICE_NAME) -> bool:
    """Return True if the systemd --user service is currently running."""
    proc = _run_systemctl(["is-active", service])
    return proc.returncode == 0 and proc.stdout.strip() == "active"


def restart_service(service: str = SERVICE_NAME) -> tuple[bool, str]:
    """Restart the systemd --user service."""
    proc = _run_systemctl(["restart", service])
    if proc.returncode != 0:
        return False, proc.stderr.strip() or proc.stdout.strip() or "systemctl restart failed"
    return True, "restarted"


def start_service(service: str = SERVICE_NAME) -> tuple[bool, str]:
    """Start the systemd --user service."""
    proc = _run_systemctl(["start", service])
    if proc.returncode != 0:
        return False, proc.stderr.strip() or proc.stdout.strip() or "systemctl start failed"
    return True, "started"

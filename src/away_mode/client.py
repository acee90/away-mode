"""Zero-dependency client for away-mode (Unix socket, HTTP/Tailscale, or SSH)."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class ClientError(RuntimeError):
    """Raised when communicating with away-mode server fails."""


def default_socket_path() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("TEMP", Path.home())) / "away-mode.sock"
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    runtime_path = Path(runtime_dir)
    if runtime_path.is_dir():
        return runtime_path / "away-mode.sock"
    return Path(f"/tmp/away-mode-{os.getuid()}.sock")


@dataclass
class ClientConfig:
    socket_path: Path | None = None
    url: str = ""
    token: str = ""
    ssh_target: str = ""
    timeout: float = 5.0

    @classmethod
    def from_env(cls) -> ClientConfig:
        sock = os.environ.get("AWAY_MODE_SOCKET", "").strip()
        return cls(
            socket_path=Path(sock) if sock else default_socket_path(),
            url=os.environ.get("AWAY_MODE_URL", "").strip(),
            token=os.environ.get("AWAY_MODE_TOKEN", "").strip(),
            ssh_target=os.environ.get("AWAY_MODE_SSH", "").strip(),
        )


class AwayModeClient:
    """Thin client supporting local Unix socket, HTTP/Webhook, and SSH."""

    def __init__(self, cfg: ClientConfig | None = None) -> None:
        self._cfg = cfg or ClientConfig.from_env()

    def status(self) -> dict[str, Any]:
        return self._execute("status")

    def on(self) -> dict[str, Any]:
        return self._execute("on")

    def off(self) -> dict[str, Any]:
        return self._execute("off")

    def toggle(self) -> dict[str, Any]:
        return self._execute("toggle")

    def set_power_profile(self, profile: str) -> dict[str, Any]:
        clean = profile.strip().lower()
        if self._cfg.ssh_target:
            return self._via_ssh("status")
        if self._cfg.url:
            base = self._cfg.url.rstrip("/")
            url = f"{base}/power_profile"
            headers = {
                "User-Agent": "away-mode-client/0.1.0",
                "Content-Type": "application/json",
            }
            if self._cfg.token:
                headers["X-Token"] = self._cfg.token
            req = urllib.request.Request(
                url,
                data=json.dumps({"profile": clean}).encode("utf-8"),
                method="POST",
                headers=headers,
            )
            try:
                with urllib.request.urlopen(req, timeout=self._cfg.timeout) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", errors="replace")
                raise ClientError(f"HTTP {exc.code}: {body}") from exc
            except urllib.error.URLError as exc:
                raise ClientError(f"HTTP connection failed ({url}): {exc.reason}") from exc
        sock = self._cfg.socket_path or default_socket_path()
        if sock.exists():
            return self._via_unix(sock, "set_power_profile", extra={"profile": clean})
        raise ClientError(
            f"Cannot reach away-mode daemon (no socket at {sock}, no AWAY_MODE_URL, no AWAY_MODE_SSH)."
        )

    def _execute(self, action: str) -> dict[str, Any]:
        if self._cfg.ssh_target:
            return self._via_ssh(action)
        if self._cfg.url:
            return self._via_http(action)
        sock = self._cfg.socket_path or default_socket_path()
        if sock.exists():
            return self._via_unix(sock, action)
        raise ClientError(
            f"Cannot reach away-mode daemon (no socket at {sock}, no AWAY_MODE_URL, no AWAY_MODE_SSH)."
        )

    def _via_unix(self, sock_path: Path, action: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(self._cfg.timeout)
                sock.connect(str(sock_path))
                body: dict[str, Any] = {"action": action, "reason": "client"}
                if extra:
                    body.update(extra)
                payload = json.dumps(body) + "\n"
                sock.sendall(payload.encode("utf-8"))
                chunks: list[bytes] = []
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    if b"\n" in chunk:
                        break
            data = json.loads(b"".join(chunks).decode("utf-8").strip())
        except OSError as exc:
            raise ClientError(f"Unix socket error ({sock_path}): {exc}") from exc

        if "error" in data:
            raise ClientError(f"Server error: {data}")
        return data

    def _via_http(self, action: str) -> dict[str, Any]:
        base = self._cfg.url.rstrip("/")
        if action == "status":
            url = f"{base}/status"
            method = "GET"
        elif self._cfg.token:
            # Prefer /webhook when token is provided (works over Tailscale/VPN)
            if action == "toggle":
                url = f"{base}/state?state=toggle"
            else:
                url = f"{base}/webhook?state={action}"
            method = "POST"
        else:
            url = f"{base}/state?state={action}"
            method = "POST"

        headers = {"User-Agent": "away-mode-client/0.1.0"}
        if self._cfg.token:
            headers["X-Token"] = self._cfg.token
        req = urllib.request.Request(url, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self._cfg.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise ClientError(f"HTTP {exc.code}: {body}") from exc
        except urllib.error.URLError as exc:
            raise ClientError(f"HTTP connection failed ({url}): {exc.reason}") from exc

    def _via_ssh(self, action: str) -> dict[str, Any]:
        cmd = ["ssh", self._cfg.ssh_target, "away-mode", action]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=self._cfg.timeout + 5)
        if proc.returncode != 0:
            raise ClientError(f"SSH command failed: {proc.stderr.strip() or proc.stdout.strip()}")
        try:
            return json.loads(proc.stdout.strip())
        except json.JSONDecodeError as exc:
            raise ClientError(f"Invalid JSON from SSH remote: {proc.stdout.strip()}") from exc

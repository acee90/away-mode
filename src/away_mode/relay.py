"""Outbound WebSocket relay client & QR/code pairing (pure Python stdlib)."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import shutil
import socket
import ssl
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from away_mode.state import Mode, StateManager, TransitionResult

logger = logging.getLogger(__name__)

DEFAULT_DEVICE_PATH = (
    (Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "away-mode" / "device.json")
    if os.name == "nt"
    else (Path.home() / ".config" / "away-mode" / "device.json")
)
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


@dataclass(frozen=True)
class DeviceIdentity:
    device_id: str
    device_secret: str


def load_or_create_identity(path: Path = DEFAULT_DEVICE_PATH) -> DeviceIdentity:
    """Load persistent device_id & device_secret or create new ones."""
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        return DeviceIdentity(
            device_id=str(data["device_id"]),
            device_secret=str(data["device_secret"]),
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    ident = DeviceIdentity(
        device_id=secrets.token_hex(12),
        device_secret=secrets.token_urlsafe(32),
    )
    path.write_text(
        json.dumps({"device_id": ident.device_id, "device_secret": ident.device_secret}, indent=2),
        encoding="utf-8",
    )
    path.chmod(0o600)
    return ident


def request_pairing_code(relay_url: str, identity: DeviceIdentity) -> dict[str, Any]:
    """Request a 6-digit one-time pairing code from the Cloudflare Relay."""
    url = f"{relay_url.rstrip('/')}/api/pair/init"
    hostname = socket.gethostname().strip()
    payload: dict[str, Any] = {
        "device_id": identity.device_id,
        "device_secret": identity.device_secret,
    }
    if hostname:
        payload["device_name"] = hostname
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "User-Agent": "away-mode/0.1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Pairing init failed ({exc.code}): {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Cannot reach relay at {url}: {exc.reason}") from exc


def render_qr_terminal(text: str) -> str | None:
    """Render a terminal QR code using built-in pure-Python encoder (with qrencode fallback)."""
    try:
        from away_mode.qr import render_qr_ansi

        return render_qr_ansi(text)
    except Exception:
        if not shutil.which("qrencode"):
            return None
        proc = subprocess.run(["qrencode", "-t", "ANSIUTF8", text], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            return proc.stdout
        return None


def _build_ws_frame(opcode: int, payload: bytes) -> bytes:
    """Encode a masked RFC 6455 client WebSocket frame."""
    header = bytearray([0x80 | (opcode & 0x0F)])
    length = len(payload)
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))

    mask = os.urandom(4)
    header.extend(mask)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return bytes(header) + masked


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("WebSocket closed by peer")
        buf.extend(chunk)
    return bytes(buf)


def _read_ws_frame(sock: socket.socket) -> tuple[int, bytes]:
    """Decode a single RFC 6455 server WebSocket frame."""
    b1, b2 = _recv_exact(sock, 2)
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    if length == 126:
        (length,) = struct.unpack("!H", _recv_exact(sock, 2))
    elif length == 127:
        (length,) = struct.unpack("!Q", _recv_exact(sock, 8))
    mask = _recv_exact(sock, 4) if masked else b""
    payload = _recv_exact(sock, length)
    if masked:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return opcode, payload


def _connect_websocket(ws_url: str, timeout: float = 10.0) -> socket.socket:
    parsed = urllib.parse.urlparse(ws_url)
    is_tls = parsed.scheme in ("wss", "https")
    host = parsed.hostname or ""
    port = parsed.port or (443 if is_tls else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    raw_sock = socket.create_connection((host, port), timeout=timeout)
    if is_tls:
        ctx = ssl.create_default_context()
        sock: socket.socket = ctx.wrap_socket(raw_sock, server_hostname=host)
    else:
        sock = raw_sock

    ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
    host_header = f"{host}:{port}" if parsed.port else host
    req = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: {host_header}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {ws_key}\r\n"
        "Sec-WebSocket-Version: 13\r\n\r\n"
    )
    sock.sendall(req.encode("ascii"))

    response_buf = bytearray()
    while b"\r\n\r\n" not in response_buf:
        chunk = sock.recv(4096)
        if not chunk:
            sock.close()
            raise ConnectionError("WebSocket handshake failed: empty response")
        response_buf.extend(chunk)

    header_block = response_buf.split(b"\r\n\r\n", 1)[0].decode("iso-8859-1")
    status_line = header_block.splitlines()[0]
    if " 101 " not in status_line:
        sock.close()
        raise ConnectionError(f"WebSocket handshake rejected: {status_line}")

    expected_accept = base64.b64encode(hashlib.sha1((ws_key + WS_GUID).encode("ascii")).digest()).decode("ascii")
    if expected_accept not in header_block:
        sock.close()
        raise ConnectionError("WebSocket handshake failed: invalid Sec-WebSocket-Accept")

    sock.settimeout(30.0)
    return sock


class RelayAgent:
    """Maintains an outbound WebSocket connection to the Cloudflare Relay."""

    def __init__(
        self,
        relay_url: str,
        state_manager: StateManager,
        identity_path: Path = DEFAULT_DEVICE_PATH,
    ) -> None:
        self._relay_url = relay_url.strip().rstrip("/")
        self._state_manager = state_manager
        self._identity_path = identity_path
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._sock_lock = threading.Lock()
        self._sock: socket.socket | None = None
        self.connected = False
        self.connected_clients = 0
        self._status_listeners: list[Any] = []

    def subscribe_status(self, callback: Any) -> None:
        self._status_listeners.append(callback)

    def _notify_status(self) -> None:
        for cb in list(self._status_listeners):
            try:
                cb(self.connected, self.connected_clients)
            except Exception:
                logger.exception("Relay status listener failed")

    def start(self) -> None:
        if not self._relay_url:
            logger.info("Relay URL not configured; outbound relay disabled")
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._state_manager.subscribe(self._on_state_changed)
        if hasattr(self._state_manager, "subscribe_telemetry"):
            self._state_manager.subscribe_telemetry(self._send_state)
        self._thread = threading.Thread(target=self._run, name="away-mode-relay", daemon=True)
        self._thread.start()
        logger.info("Outbound relay agent started (%s)", self._relay_url)

    def stop(self) -> None:
        self._stop_event.set()
        with self._sock_lock:
            if self._sock is not None:
                try:
                    self._sock.sendall(_build_ws_frame(0x8, b""))
                except Exception:
                    pass
                try:
                    self._sock.close()
                except Exception:
                    pass
                self._sock = None
        if self._thread is not None:
            self._thread.join(timeout=5)
        logger.info("Outbound relay agent stopped")

    def _ws_url(self, ident: DeviceIdentity) -> str:
        parsed = urllib.parse.urlparse(self._relay_url)
        scheme = "wss" if parsed.scheme in ("https", "wss") else "ws"
        qs = urllib.parse.urlencode({"device_id": ident.device_id, "secret": ident.device_secret})
        return f"{scheme}://{parsed.netloc}/ws/device?{qs}"

    def _send_state(self) -> None:
        payload = {"type": "state", **self._state_manager.status()}
        raw = json.dumps(payload).encode("utf-8")
        with self._sock_lock:
            if self._sock is not None:
                try:
                    self._sock.sendall(_build_ws_frame(0x1, raw))
                except OSError:
                    pass

    def _on_state_changed(self, _res: TransitionResult) -> None:
        self._send_state()

    def _handle_message(self, text: str) -> None:
        try:
            msg = json.loads(text)
        except json.JSONDecodeError:
            return
        msg_type = msg.get("type")
        if msg_type == "clients":
            self.connected_clients = int(msg.get("count", 0) or 0)
            self._notify_status()
            return
        if msg_type != "command":
            return
        action = str(msg.get("action", "")).lower()
        try:
            if action == "on":
                self._state_manager.set_mode(Mode.REMOTE, reason="relay")
            elif action == "off":
                self._state_manager.set_mode(Mode.NORMAL, reason="relay")
            elif action == "toggle":
                self._state_manager.toggle(reason="relay")
            elif action == "status":
                self._send_state()
            elif action == "set_power_profile":
                profile = str(msg.get("profile", "")).strip().lower()
                if profile and hasattr(self._state_manager, "set_power_profile"):
                    self._state_manager.set_power_profile(profile, reason="relay")
        except Exception as exc:
            logger.error("Failed to execute relay command '%s': %s", action, exc)
            self._send_state()

    def _run(self) -> None:
        ident = load_or_create_identity(self._identity_path)
        ws_url = self._ws_url(ident)
        backoff = 2.0

        while not self._stop_event.is_set():
            sock: socket.socket | None = None
            try:
                sock = _connect_websocket(ws_url)
                with self._sock_lock:
                    self._sock = sock
                self.connected = True
                self._notify_status()
                backoff = 2.0
                logger.info("Connected to relay as device %s", ident.device_id)
                self._send_state()
                last_telemetry_push = time.monotonic()

                while not self._stop_event.is_set():
                    try:
                        opcode, payload = _read_ws_frame(sock)
                    except TimeoutError:
                        # Keepalive ping
                        with self._sock_lock:
                            if self._sock is not None:
                                self._sock.sendall(_build_ws_frame(0x9, b"ping"))
                        if self.connected_clients > 0 and (time.monotonic() - last_telemetry_push) >= 10.0:
                            self._send_state()
                            last_telemetry_push = time.monotonic()
                        continue

                    if opcode == 0x1:  # Text
                        self._handle_message(payload.decode("utf-8", errors="replace"))
                        if self.connected_clients > 0 and (time.monotonic() - last_telemetry_push) >= 10.0:
                            self._send_state()
                            last_telemetry_push = time.monotonic()
                    elif opcode == 0x9:  # Ping -> Pong
                        with self._sock_lock:
                            if self._sock is not None:
                                self._sock.sendall(_build_ws_frame(0xA, payload))
                    elif opcode == 0x8:  # Close
                        break
            except Exception as exc:
                logger.warning("Relay connection error: %s (retrying in %.0fs)", exc, backoff)
            finally:
                self.connected = False
                self.connected_clients = 0
                self._notify_status()
                with self._sock_lock:
                    if self._sock is not None:
                        try:
                            self._sock.close()
                        except Exception:
                            pass
                        self._sock = None
                if sock is not None:
                    try:
                        sock.close()
                    except Exception:
                        pass

            self._stop_event.wait(timeout=backoff)
            backoff = min(backoff * 2, 30.0)

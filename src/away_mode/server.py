"""Lightweight HTTP API & Webhook server for away-mode."""

from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import os
import socket
import socketserver
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from away_mode.config import ServerConfig
from away_mode.state import Mode, StateManager

logger = logging.getLogger(__name__)


def _parse_ip(raw_ip: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    ip = ipaddress.ip_address(raw_ip)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def is_ip_allowed(client_ip: str, allowed_cidrs: list[str]) -> bool:
    """Return True if client_ip falls within any configured CIDR."""
    try:
        addr = _parse_ip(client_ip)
    except ValueError:
        return False

    for cidr in allowed_cidrs:
        try:
            net = ipaddress.ip_network(cidr, strict=False)
            if addr in net:
                return True
        except ValueError:
            logger.warning("Invalid CIDR in allowed_cidrs: %s", cidr)
    return False


def is_loopback(client_ip: str) -> bool:
    try:
        return _parse_ip(client_ip).is_loopback
    except ValueError:
        return False


class _AwayModeHandler(BaseHTTPRequestHandler):
    server: AwayModeHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:
        logger.debug("HTTP %s - %s", self.client_address[0], format % args)

    def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _check_cidr(self) -> bool:
        client_ip = self.client_address[0]
        if not is_ip_allowed(client_ip, self.server.cfg.allowed_cidrs):
            logger.warning("Rejected request from disallowed IP: %s", client_ip)
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden_ip"})
            return False
        return True

    def _check_token(self, require_always: bool) -> bool:
        client_ip = self.client_address[0]
        if not require_always and is_loopback(client_ip):
            return True

        expected = self.server.cfg.token
        if not expected or expected == "CHANGE_ME_TO_A_SECURE_RANDOM_TOKEN":
            logger.warning("Webhook token is not configured; rejecting remote request")
            self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "token_not_configured"})
            return False

        provided = self.headers.get("X-Token", "")
        if not provided or not hmac.compare_digest(provided, expected):
            logger.warning("Unauthorized request from %s (invalid X-Token)", client_ip)
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
            return False
        return True

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(min(length, 65536))
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _extract_state(self, parsed_query: dict[str, list[str]]) -> str | None:
        if "state" in parsed_query and parsed_query["state"]:
            return parsed_query["state"][0].strip().lower()
        body = self._read_json_body()
        if "state" in body and isinstance(body["state"], str):
            return body["state"].strip().lower()
        return None

    def _apply_state(self, state_val: str | None, reason: str) -> None:
        if state_val in ("on", "remote"):
            res = self.server.state_manager.set_mode(Mode.REMOTE, reason=reason)
        elif state_val in ("off", "normal"):
            res = self.server.state_manager.set_mode(Mode.NORMAL, reason=reason)
        elif state_val == "toggle":
            res = self.server.state_manager.toggle(reason=reason)
        else:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "invalid_state", "message": "Expected state=on|off|toggle"},
            )
            return

        self._send_json(
            HTTPStatus.OK,
            {
                "mode": res.current.value,
                "previous": res.previous.value,
                "changed": res.changed,
                "reason": res.reason,
                "state": "on" if res.current == Mode.REMOTE else "off",
                "timestamp": res.timestamp,
            },
        )

    def do_GET(self) -> None:
        if not self._check_cidr():
            return
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        if parsed.path == "/status":
            if not self._check_token(require_always=False):
                return
            self._send_json(HTTPStatus.OK, self.server.state_manager.status())
            return

        if parsed.path == "/webhook":
            if not self._check_token(require_always=True):
                return
            self._apply_state(self._extract_state(query), reason="webhook")
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

    def do_POST(self) -> None:
        if not self._check_cidr():
            return
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        if parsed.path == "/webhook":
            if not self._check_token(require_always=True):
                return
            self._apply_state(self._extract_state(query), reason="webhook")
            return

        if parsed.path == "/state":
            if not self._check_token(require_always=False):
                return
            self._apply_state(self._extract_state(query), reason="api")
            return

        if parsed.path == "/power_profile":
            if not self._check_token(require_always=False):
                return
            profile = query.get("profile", [""])[0].strip().lower()
            if not profile:
                body = self._read_json_body()
                if isinstance(body.get("profile"), str):
                    profile = body["profile"].strip().lower()
            try:
                status_payload = self.server.state_manager.set_power_profile(profile, reason="api")
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_profile", "message": str(exc)})
                return
            self._send_json(HTTPStatus.OK, status_payload)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})


class AwayModeHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        cfg: ServerConfig,
        state_manager: StateManager,
    ) -> None:
        self.cfg = cfg
        self.state_manager = state_manager
        super().__init__(server_address, _AwayModeHandler)


class WebhookServer:
    """Lifecycle wrapper for AwayModeHTTPServer."""

    def __init__(self, cfg: ServerConfig, state_manager: StateManager) -> None:
        self._cfg = cfg
        self._httpd = AwayModeHTTPServer((cfg.host, cfg.port), cfg, state_manager)
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self._httpd.server_address[1]

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="away-mode-http",
            daemon=True,
        )
        self._thread.start()
        logger.info("HTTP server listening on %s:%s", self._cfg.host, self.port)

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)
        logger.info("HTTP server stopped")


def _dispatch_action(
    state_manager: StateManager,
    action: str,
    reason: str,
    profile: str = "",
) -> dict[str, Any]:
    action = (action or "").strip().lower()
    if action == "status":
        return state_manager.status()
    if action == "set_power_profile":
        try:
            return state_manager.set_power_profile(profile, reason=reason)
        except ValueError as exc:
            return {"error": "invalid_profile", "message": str(exc)}
    if action in ("on", "remote"):
        res = state_manager.set_mode(Mode.REMOTE, reason=reason)
    elif action in ("off", "normal"):
        res = state_manager.set_mode(Mode.NORMAL, reason=reason)
    elif action == "toggle":
        res = state_manager.toggle(reason=reason)
    else:
        return {"error": "invalid_action", "message": "Expected action: status|on|off|toggle|set_power_profile"}

    return {
        "mode": res.current.value,
        "previous": res.previous.value,
        "changed": res.changed,
        "reason": res.reason,
        "state": "on" if res.current == Mode.REMOTE else "off",
        "timestamp": res.timestamp,
    }


class _UnixControlHandler(socketserver.StreamRequestHandler):
    server: _ThreadingUnixServer  # type: ignore[assignment]

    def handle(self) -> None:
        raw = self.rfile.readline(65536)
        if not raw:
            return
        try:
            req = json.loads(raw.decode("utf-8"))
            action = req.get("action", "") if isinstance(req, dict) else ""
            reason = req.get("reason", "cli_ssh") if isinstance(req, dict) else "cli_ssh"
            profile = str(req.get("profile", "")) if isinstance(req, dict) else ""
            resp = _dispatch_action(self.server.state_manager, action, reason=reason, profile=profile)
        except Exception as exc:
            resp = {"error": "bad_request", "message": str(exc)}
        self.wfile.write((json.dumps(resp) + "\n").encode("utf-8"))
        self.wfile.flush()


if hasattr(socketserver, "UnixStreamServer"):

    class _ThreadingUnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True

        def __init__(self, server_address: str, state_manager: StateManager) -> None:
            self.state_manager = state_manager
            super().__init__(server_address, _UnixControlHandler)


class UnixControlServer:
    """Local Unix domain socket server for zero-config CLI/SSH control."""

    def __init__(self, socket_path: Path, state_manager: StateManager) -> None:
        self._socket_path = Path(socket_path)
        self._state_manager = state_manager
        self._server = None
        self._thread: threading.Thread | None = None

    @property
    def socket_path(self) -> Path:
        return self._socket_path

    def start(self) -> None:
        if not hasattr(socketserver, "UnixStreamServer"):
            raise RuntimeError("UnixControlServer is not supported on this platform")
        self._socket_path.parent.mkdir(parents=True, exist_ok=True)
        if self._socket_path.exists():
            self._socket_path.unlink()
        self._server = _ThreadingUnixServer(str(self._socket_path), self._state_manager)
        os.chmod(self._socket_path, 0o600)
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="away-mode-unix",
            daemon=True,
        )
        self._thread.start()
        logger.info("Unix control socket listening on %s", self._socket_path)

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
        if self._socket_path.exists():
            try:
                self._socket_path.unlink()
            except OSError:
                pass
        logger.info("Unix control socket stopped")


def send_unix_command(socket_path: Path, action: str, reason: str = "cli", timeout: float = 5.0) -> dict[str, Any]:
    """Send a control command over the local Unix domain socket."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(str(socket_path))
        payload = json.dumps({"action": action, "reason": reason}) + "\n"
        sock.sendall(payload.encode("utf-8"))
        chunks: list[bytes] = []
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            chunks.append(chunk)
            if b"\n" in chunk:
                break
    return json.loads(b"".join(chunks).decode("utf-8").strip())

"""CLI entry point for away-mode."""

from __future__ import annotations

import argparse
import json
import logging
import secrets
import sys
import urllib.error
import urllib.request
from pathlib import Path

from away_mode.config import DEFAULT_CONFIG_PATH, Config, default_socket_path, load_config
from away_mode.daemon import AwayModeDaemon
from away_mode.server import send_unix_command


def _setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def _api_base_url(cfg: Config) -> str:
    host = cfg.server.host
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    return f"http://{host}:{cfg.server.port}"


def _request_api(cfg: Config, path: str, method: str = "GET") -> dict:
    url = f"{_api_base_url(cfg)}{path}"
    headers = {}
    if cfg.server.token:
        headers["X-Token"] = cfg.server.token
    req = urllib.request.Request(url, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        print(f"Error ({exc.code}): {body}", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as exc:
        print(
            f"Cannot connect to away-mode daemon at {url}: {exc.reason}\n"
            "Is the service running? Try: systemctl --user start away-mode",
            file=sys.stderr,
        )
        sys.exit(1)


def _cmd_init_config(config_path: Path) -> int:
    if config_path.exists():
        print(f"Config already exists at {config_path}")
        return 0
    config_path.parent.mkdir(parents=True, exist_ok=True)
    example = Path(__file__).resolve().parents[2] / "config" / "config.example.toml"
    token = secrets.token_urlsafe(32)
    if example.exists():
        content = example.read_text(encoding="utf-8").replace(
            "CHANGE_ME_TO_A_SECURE_RANDOM_TOKEN", token
        )
    else:
        content = (
            "[display]\nbackend = \"auto\"\nvirtual_connector = \"Virtual-1\"\n\n"
            f"[server]\nhost = \"127.0.0.1\"\nport = 8765\ntoken = \"{token}\"\n"
        )
    config_path.write_text(content, encoding="utf-8")
    config_path.chmod(0o600)
    print(f"Created config at {config_path}")
    print(f"Generated webhook X-Token: {token}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="away-mode",
        description="Ubuntu remote control mode & physical monitor failsafe CLI",
    )
    parser.add_argument("-c", "--config", help="Path to config.toml")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")

    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("on", help="Switch to REMOTE mode (virtual primary, physical monitor OFF)")
    sub.add_parser("off", help="Switch to NORMAL mode (physical monitor primary, virtual OFF)")
    sub.add_parser("toggle", help="Toggle between NORMAL and REMOTE mode")
    sub.add_parser("status", help="Show current mode status")
    sub.add_parser("daemon", help="Run the background away-mode daemon")
    sub.add_parser("gui", help="Open Settings & Control GUI window")
    sub.add_parser("init-config", help="Create default config.toml with a random X-Token")
    return parser


def _send_command(cfg: Config, action: str) -> dict:
    sock_path = Path(cfg.server.socket_path) if cfg.server.socket_path else default_socket_path()
    if sock_path.exists():
        try:
            res = send_unix_command(sock_path, action, reason="cli")
            if "error" in res:
                print(f"Error: {res}", file=sys.stderr)
                sys.exit(1)
            return res
        except OSError as exc:
            logging.getLogger(__name__).debug("Unix socket request failed (%s), falling back to HTTP", exc)

    if action == "status":
        return _request_api(cfg, "/status", method="GET")
    return _request_api(cfg, f"/state?state={action}", method="POST")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _setup_logging(args.verbose)

    config_path = Path(args.config) if args.config else DEFAULT_CONFIG_PATH
    if args.command == "init-config":
        return _cmd_init_config(config_path)

    cfg = load_config(config_path)

    if args.command == "daemon":
        daemon = AwayModeDaemon(cfg)
        daemon.run_forever()
        return 0

    if args.command == "gui":
        from away_mode.gui import launch_gui

        return launch_gui(config_path)

    if args.command in ("status", "on", "off", "toggle"):
        res = _send_command(cfg, args.command)
    else:
        parser.print_help()
        return 2

    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

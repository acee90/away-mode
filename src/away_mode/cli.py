"""CLI entry point for away-mode (client & server)."""

from __future__ import annotations

import argparse
import json
import logging
import secrets
import sys
from pathlib import Path

from away_mode.client import AwayModeClient, ClientConfig, ClientError
from away_mode.config import DEFAULT_CONFIG_PATH, Config, default_socket_path, load_config


def _setup_logging(verbose: bool, log_to_file: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_to_file and sys.platform == "win32":
        import os

        log_dir = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "away-mode"
        log_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_dir / "daemon.log", encoding="utf-8"))
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )


def _api_base_url(cfg: Config) -> str:
    host = cfg.server.host
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    return f"http://{host}:{cfg.server.port}"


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
        description="Control an Ubuntu PC's physical monitor and virtual display",
    )
    parser.add_argument("-c", "--config", help="Path to config.toml")
    parser.add_argument("--url", help="Remote server URL (e.g. http://100.x.y.z:8765)")
    parser.add_argument("--token", help="Webhook X-Token for remote HTTP control")
    parser.add_argument("--ssh", help="Control remote host via SSH (e.g. user@host)")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")

    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("on", help="Enable Away Mode: turn the monitor OFF and use a virtual display")
    sub.add_parser("off", help="End Away Mode: turn the monitor ON and restore its display")
    sub.add_parser("toggle", help="Turn the physical monitor on or off")
    sub.add_parser("status", help="Show the display state and last change")
    sub.add_parser("daemon", help="Run the background away-mode server daemon")
    sub.add_parser("gui", help="Open Settings & Control GUI window")
    pair_parser = sub.add_parser("pair", help="Generate a 6-digit pairing code & QR for client apps")
    pair_parser.add_argument("--relay", help="Cloudflare Relay URL (overrides config relay.url)")
    pair_parser.add_argument("--gui", action="store_true", help="Show QR and pairing code in a GUI window")
    sub.add_parser("mcp", help="Run MCP stdio server for AI agents (Claude, Gemini, GPT)")
    sub.add_parser("init-config", help="Create default config.toml with a random X-Token")
    uninstall_parser = sub.add_parser("uninstall", help="Uninstall away-mode service, launchers, and desktop entry")
    uninstall_parser.add_argument("--purge", action="store_true", help="Also remove ~/.config/away-mode and udev rule")
    return parser


def _build_client(args: argparse.Namespace, cfg: Config) -> AwayModeClient:
    sock_path = Path(cfg.server.socket_path) if cfg.server.socket_path else default_socket_path()
    # If neither --ssh nor --url is passed and no local socket exists, fall back to configured HTTP endpoint
    url = args.url or ""
    if not url and not args.ssh and (sys.platform == "win32" or (not sock_path.exists() and Path(args.config or DEFAULT_CONFIG_PATH).exists())):
        url = _api_base_url(cfg)
    return AwayModeClient(
        ClientConfig(
            socket_path=sock_path,
            url=url,
            token=args.token or cfg.server.token,
            ssh_target=args.ssh or "",
        )
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _setup_logging(args.verbose, log_to_file=(args.command == "daemon"))

    config_path = Path(args.config) if args.config else DEFAULT_CONFIG_PATH
    if args.command == "init-config":
        return _cmd_init_config(config_path)

    if args.command == "mcp":
        from away_mode.mcp_server import main as mcp_main

        return mcp_main()

    if args.command == "uninstall":
        import subprocess
        import sys as _sys

        if _sys.platform == "win32":
            script = Path(__file__).resolve().parents[2] / "scripts" / "uninstall.ps1"
            if not script.exists():
                print(f"Error: uninstall script not found at {script}", file=sys.stderr)
                return 1
            cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
            if args.purge:
                cmd.append("-Purge")
            return subprocess.run(cmd, check=False).returncode

        script = Path(__file__).resolve().parents[2] / "scripts" / "uninstall.sh"
        if not script.exists():
            print(f"Error: uninstall script not found at {script}", file=sys.stderr)
            return 1
        cmd = ["bash", str(script)]
        if args.purge:
            cmd.append("--purge")
        return subprocess.run(cmd, check=False).returncode

    cfg = load_config(config_path)

    if args.command == "daemon":
        try:
            from away_mode.daemon import AwayModeDaemon

            daemon = AwayModeDaemon(cfg)
            daemon.run_forever()
        except Exception:
            logging.getLogger(__name__).exception("Daemon crashed")
            return 1
        return 0

    if args.command == "gui":
        from away_mode.gui import launch_gui

        return launch_gui(config_path)

    if args.command == "pair":
        if args.gui:
            from away_mode.gui import launch_pair_gui

            return launch_pair_gui(config_path, relay_url=args.relay or "")

        from away_mode.relay import load_or_create_identity, render_qr_terminal, request_pairing_code

        relay_url = (args.relay or cfg.relay.url).strip()
        if not relay_url:
            print(
                "Error: Relay URL is not configured. Pass --relay https://<your-worker>.workers.dev "
                "or set [relay] url in config.toml.",
                file=sys.stderr,
            )
            return 1
        ident = load_or_create_identity()
        try:
            res = request_pairing_code(relay_url, ident)
        except RuntimeError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        qr = render_qr_terminal(res["pair_url"])
        if qr:
            print(qr)
        print(f"Pairing Code : {res['code']}  (valid for 5 minutes)")
        print(f"Client URL   : {res['pair_url']}")
        print(f"Device ID    : {ident.device_id}")
        return 0

    client = _build_client(args, cfg)
    try:
        if args.command == "status":
            res = client.status()
        elif args.command == "on":
            res = client.on()
        elif args.command == "off":
            res = client.off()
        elif args.command == "toggle":
            res = client.toggle()
        else:
            parser.print_help()
            return 2
    except ClientError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

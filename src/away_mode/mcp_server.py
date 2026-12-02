"""Pure-stdlib MCP (Model Context Protocol) stdio server for AI agents (Claude, Gemini, GPT)."""

from __future__ import annotations

import json
import sys
from typing import Any

from away_mode.client import AwayModeClient, ClientConfig, ClientError

SERVER_INFO = {
    "name": "away-mode",
    "version": "0.1.0",
}

TOOLS = [
    {
        "name": "away_mode_status",
        "description": (
            "Read the physical monitor state (NORMAL means ON, REMOTE means OFF), "
            "live CPU/GPU power & thermal telemetry, and NORMAL vs REMOTE power savings stats."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "away_mode_on",
        "description": "Turn the physical monitor OFF (DPMS or virtual display), inhibit sleep, and apply the REMOTE power profile.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "away_mode_off",
        "description": "Turn the physical monitor ON and restore the original sleep policy and power profile.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "away_mode_toggle",
        "description": "Toggle the physical monitor between ON (NORMAL) and OFF (REMOTE).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "away_mode_set_power_profile",
        "description": "Set the REMOTE power profile policy (adaptive, power-saver, balanced, performance, or none).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "profile": {
                    "type": "string",
                    "enum": ["adaptive", "power-saver", "balanced", "performance", "none"],
                }
            },
            "required": ["profile"],
            "additionalProperties": False,
        },
    },
]


class AwayModeMCPServer:
    """Handles MCP JSON-RPC 2.0 requests over stdio."""

    def __init__(self, client: AwayModeClient | None = None) -> None:
        self._client = client or AwayModeClient(ClientConfig.from_env())

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any] | None:
        method = req.get("method")
        req_id = req.get("id")

        # Notifications have no id and expect no response
        if req_id is None:
            return None

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

        if method == "tools/call":
            params = req.get("params") or {}
            tool_name = params.get("name", "")
            arguments = params.get("arguments") or {}
            return self._call_tool(req_id, tool_name, arguments)

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def _call_tool(self, req_id: Any, tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        action_map = {
            "away_mode_status": self._client.status,
            "away_mode_on": self._client.on,
            "away_mode_off": self._client.off,
            "away_mode_toggle": self._client.toggle,
        }
        fn = action_map.get(tool_name)
        if fn is None and tool_name != "away_mode_set_power_profile":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": f"Unknown tool: {tool_name}"},
            }
        try:
            if tool_name == "away_mode_set_power_profile":
                profile = str((arguments or {}).get("profile", "")).strip()
                if not profile:
                    return {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32602, "message": "Missing required argument: profile"},
                    }
                data = self._client.set_power_profile(profile)
            else:
                data = fn()  # type: ignore[misc]
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(data, indent=2)}],
                    "isError": False,
                },
            }
        except ClientError as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            }


def main() -> int:
    server = AwayModeMCPServer()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = server.handle_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

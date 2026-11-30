---
name: away-mode
description: Control Ubuntu Desktop remote mode (NORMAL vs REMOTE), turning off physical monitors and switching to a virtual primary display before/after remote work via MCP, SSH, or Tailscale Webhook.
---

# away-mode Remote Control Skill

Use this skill when an AI agent (Claude, Gemini, GPT) or remote user needs to control an Ubuntu Desktop's physical monitor and sleep policy during remote sessions.

## Available Operations

1. **Check current state (`NORMAL` or `REMOTE`)**
   - MCP tool: `away_mode_status`
   - Local / inside-SSH CLI: `away-mode status`
   - Remote SSH CLI: `away-mode --ssh <user>@<host> status`
   - Tailscale / HTTP: `away-mode --url http://<tailscale-ip>:8765 --token <X_TOKEN> status`

2. **Enable Remote Mode (`REMOTE`)** — activates virtual primary display, turns off physical monitor, prevents OS suspend
   - MCP tool: `away_mode_on`
   - Local / inside-SSH CLI: `away-mode on`
   - Remote SSH CLI: `away-mode --ssh <user>@<host> on`
   - Tailscale / HTTP: `away-mode --url http://<tailscale-ip>:8765 --token <X_TOKEN> on`

3. **Restore Normal Mode (`NORMAL`)** — re-enables physical monitor as primary, disables virtual display, restores sleep policy
   - MCP tool: `away_mode_off`
   - Local / inside-SSH CLI: `away-mode off`
   - Remote SSH CLI: `away-mode --ssh <user>@<host> off`
   - Tailscale / HTTP: `away-mode --url http://<tailscale-ip>:8765 --token <X_TOKEN> off`

## MCP Server Configuration (Claude / Gemini / Cursor / OpenAI)

```json
{
  "mcpServers": {
    "away-mode": {
      "command": "away-mode-mcp",
      "env": {
        "AWAY_MODE_SSH": "junhee@home-ubuntu"
      }
    }
  }
}
```

Or using Tailscale HTTP Webhook instead of SSH:

```json
{
  "mcpServers": {
    "away-mode": {
      "command": "away-mode-mcp",
      "env": {
        "AWAY_MODE_URL": "http://100.x.y.z:8765",
        "AWAY_MODE_TOKEN": "<YOUR_X_TOKEN>"
      }
    }
  }
}
```

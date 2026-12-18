---
name: away-mode
description: Turn an Ubuntu PC's physical monitor on or off and switch to a virtual display for remote work via MCP, SSH, or Tailscale Webhook.
---

# away-mode Remote Control Skill

Use this skill when an AI agent (Claude, Gemini, GPT) or remote user needs to control an Ubuntu Desktop's physical monitor and sleep policy during remote sessions.

## Available Operations

1. **Check monitor power** (`NORMAL` means monitor ON, `REMOTE` means monitor OFF)
   - MCP tool: `away_mode_status`
   - Local / inside-SSH CLI: `away-mode status`
   - Remote SSH CLI: `away-mode --ssh <user>@<host> status`
   - Tailscale / HTTP: `away-mode --url http://<tailscale-ip>:8765 --token <X_TOKEN> status`

2. **Turn the monitor OFF**. The PC uses the virtual display and can prevent sleep.
   - MCP tool: `away_mode_on`
   - Local / inside-SSH CLI: `away-mode on`
   - Remote SSH CLI: `away-mode --ssh <user>@<host> on`
   - Tailscale / HTTP: `away-mode --url http://<tailscale-ip>:8765 --token <X_TOKEN> on`

3. **Turn the monitor ON**. The physical monitor becomes the primary display and the PC restores its sleep policy.
   - MCP tool: `away_mode_off`
   - Local / inside-SSH CLI: `away-mode off`
   - Remote SSH CLI: `away-mode --ssh <user>@<host> off`
   - Tailscale / HTTP: `away-mode --url http://<tailscale-ip>:8765 --token <X_TOKEN> off`

4. **Monitor and control PC fan speeds** (hwmon RPM / PWM %, with thermal failsafe back to automatic control).
   - MCP tool: `away_mode_set_fan` (`fan_id`, `mode`: `"auto"` or `"manual"`, optional `percent`: `0..100`)
   - Local / inside-SSH CLI: `away-mode fans`, `away-mode set-fan <fan_id> manual <0..100>`, `away-mode set-fan all auto`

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

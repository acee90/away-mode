use crate::client::AwayModeClient;
use serde_json::{json, Value};
use tokio::io::{self, AsyncBufReadExt, AsyncWriteExt, BufReader};

fn tools_list() -> Value {
    json!([
        {
            "name": "away_mode_status",
            "description": "Read the physical monitor state (NORMAL means ON, REMOTE means OFF), live CPU/GPU power, thermal & PC fan speed telemetry, and NORMAL vs REMOTE power savings stats.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": false}
        },
        {
            "name": "away_mode_on",
            "description": "Turn the physical monitor OFF (DPMS or virtual display), inhibit sleep, and apply the REMOTE power profile.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": false}
        },
        {
            "name": "away_mode_off",
            "description": "Turn the physical monitor ON and restore the original sleep policy and power profile.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": false}
        },
        {
            "name": "away_mode_toggle",
            "description": "Toggle the physical monitor between ON (NORMAL) and OFF (REMOTE).",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": false}
        },
        {
            "name": "away_mode_set_power_profile",
            "description": "Set the REMOTE power profile policy (adaptive, power-saver, balanced, performance, or none).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "profile": {
                        "type": "string",
                        "enum": ["adaptive", "power-saver", "balanced", "performance", "none"]
                    }
                },
                "required": ["profile"],
                "additionalProperties": false
            }
        },
        {
            "name": "away_mode_set_fan",
            "description": "Control a writable PC PWM fan speed ('manual' with 0..100 percent) or restore automatic fan curve ('auto'). Use fan_id from away_mode_status (or 'all').",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "fan_id": { "type": "string" },
                    "mode": { "type": "string", "enum": ["auto", "manual"] },
                    "percent": { "type": "integer", "minimum": 0, "maximum": 100 }
                },
                "required": ["fan_id", "mode"],
                "additionalProperties": false
            }
        }
    ])
}

pub async fn handle_mcp_request(req: &Value, client: &AwayModeClient) -> Option<Value> {
    let req_id = req.get("id")?.clone();
    if req_id.is_null() {
        return None;
    }
    let method = req.get("method").and_then(|v| v.as_str()).unwrap_or("");
    match method {
        "initialize" => Some(json!({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": { "tools": {} },
                "serverInfo": { "name": "away-mode", "version": "0.2.0" }
            }
        })),
        "ping" => Some(json!({ "jsonrpc": "2.0", "id": req_id, "result": {} })),
        "tools/list" => Some(json!({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": { "tools": tools_list() }
        })),
        "tools/call" => {
            let params = req.get("params").cloned().unwrap_or(json!({}));
            let tool = params.get("name").and_then(|v| v.as_str()).unwrap_or("");
            let args = params.get("arguments").cloned().unwrap_or(json!({}));
            let res = match tool {
                "away_mode_status" => client.status().await,
                "away_mode_on" => client.on().await,
                "away_mode_off" => client.off().await,
                "away_mode_toggle" => client.toggle().await,
                "away_mode_set_power_profile" => {
                    let prof = args.get("profile").and_then(|v| v.as_str()).unwrap_or("");
                    if prof.is_empty() {
                        return Some(json!({
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": { "code": -32602, "message": "Missing required argument: profile" }
                        }));
                    }
                    client.set_power_profile(prof).await
                }
                "away_mode_set_fan" => {
                    let fan_id = args.get("fan_id").and_then(|v| v.as_str()).unwrap_or("");
                    let mode = args.get("mode").and_then(|v| v.as_str()).unwrap_or("");
                    if fan_id.is_empty() || mode.is_empty() {
                        return Some(json!({
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": { "code": -32602, "message": "Missing required arguments: fan_id, mode" }
                        }));
                    }
                    let percent = args
                        .get("percent")
                        .and_then(|v| v.as_u64())
                        .and_then(|v| u8::try_from(v).ok());
                    client.set_fan(fan_id, mode, percent).await
                }
                _ => {
                    return Some(json!({
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": { "code": -32602, "message": format!("Unknown tool: {tool}") }
                    }));
                }
            };
            let payload = match res {
                Ok(data) => json!({
                    "content": [{ "type": "text", "text": serde_json::to_string_pretty(&data).unwrap_or_default() }],
                    "isError": false
                }),
                Err(err) => json!({
                    "content": [{ "type": "text", "text": err.to_string() }],
                    "isError": true
                }),
            };
            Some(json!({ "jsonrpc": "2.0", "id": req_id, "result": payload }))
        }
        _ => Some(json!({
            "jsonrpc": "2.0",
            "id": req_id,
            "error": { "code": -32601, "message": format!("Method not found: {method}") }
        })),
    }
}

pub async fn run_mcp_stdio(client: AwayModeClient) -> anyhow::Result<()> {
    let stdin = io::stdin();
    let mut stdout = io::stdout();
    let mut lines = BufReader::new(stdin).lines();
    while let Some(line) = lines.next_line().await? {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let resp = match serde_json::from_str::<Value>(trimmed) {
            Ok(req) => handle_mcp_request(&req, &client).await,
            Err(err) => Some(json!({
                "jsonrpc": "2.0",
                "id": Value::Null,
                "error": { "code": -32700, "message": format!("Parse error: {err}") }
            })),
        };
        if let Some(r) = resp {
            let mut bytes = serde_json::to_vec(&r)?;
            bytes.push(b'\n');
            stdout.write_all(&bytes).await?;
            stdout.flush().await?;
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::client::ClientConfig;

    #[tokio::test]
    async fn mcp_initialize_and_tools_list() {
        let client = AwayModeClient::new(ClientConfig::from_env());
        let init = handle_mcp_request(&json!({"jsonrpc":"2.0","id":1,"method":"initialize"}), &client)
            .await
            .unwrap();
        assert_eq!(init["result"]["serverInfo"]["name"], "away-mode");

        let list = handle_mcp_request(&json!({"jsonrpc":"2.0","id":2,"method":"tools/list"}), &client)
            .await
            .unwrap();
        let names: Vec<&str> = list["result"]["tools"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(|t| t["name"].as_str())
            .collect();
        assert_eq!(
            names,
            vec![
                "away_mode_status",
                "away_mode_on",
                "away_mode_off",
                "away_mode_toggle",
                "away_mode_set_power_profile",
                "away_mode_set_fan"
            ]
        );
    }
}

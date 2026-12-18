use crate::config::ServerConfig;
use crate::state::{Mode, StateManager};
use anyhow::Result;
use ipnet::IpNet;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::net::{IpAddr, SocketAddr};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::watch;
use tracing::{info, warn};

const LOCAL_UI_HTML: &str = r##"<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Away Mode Local Control</title>
  <style>
    :root { --bg: #0b1120; --card: #151f32; --card2: #0f172a; --text: #f8fafc; --muted: #94a3b8; --accent: #38bdf8; --ok: #22c55e; --border: rgba(148,163,184,0.18); }
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
    body { margin: 0; background: var(--bg); color: var(--text); display: flex; justify-content: center; padding: 28px 16px; }
    .card { width: 100%; max-width: 460px; background: var(--card); border: 1px solid var(--border); border-radius: 18px; padding: 22px; }
    h1 { margin: 0 0 6px; font-size: 20px; }
    .sub { color: var(--muted); font-size: 13px; margin-bottom: 16px; }
    .box { background: var(--card2); border: 1px solid var(--border); border-radius: 14px; padding: 16px; margin-bottom: 14px; }
    .row { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
    .btn { border: 0; border-radius: 10px; padding: 11px 16px; font-weight: 700; cursor: pointer; background: var(--accent); color: #0b1120; }
    .seg { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-top: 10px; }
    .seg button { border: 1px solid var(--border); background: var(--card); color: var(--muted); border-radius: 8px; padding: 8px 4px; font-size: 12px; font-weight: 700; cursor: pointer; }
    .seg button.active { background: var(--accent); color: #0b1120; border-color: transparent; }
    .grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 12px; }
    .metric { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 10px; text-align: center; }
    .lbl { font-size: 12px; color: var(--muted); }
    .val { font-size: 14px; font-weight: 700; margin-top: 3px; }
    .fan-list { display: flex; flex-direction: column; gap: 8px; margin-top: 10px; }
    .fan-row { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; }
    .fan-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .fan-ctrl { display: flex; align-items: center; gap: 8px; margin-top: 8px; }
    .fan-slider { flex: 1; accent-color: var(--accent); cursor: pointer; }
    .fan-btn { border: 1px solid var(--border); background: var(--card2); color: var(--text); border-radius: 6px; padding: 4px 8px; font-size: 11px; font-weight: 700; cursor: pointer; }
    .fan-btn.active { background: var(--accent); color: #0b1120; border-color: transparent; }
  </style>
</head>
<body>
  <div class="card">
    <h1>Away Mode (Local)</h1>
    <div class="sub">Rust Native Daemon · 실시간 상태 및 전력 관리</div>
    <div class="box row">
      <div>
        <div id="modeText" style="font-size:18px;font-weight:800;">--</div>
        <div id="reasonText" class="sub" style="margin:2px 0 0;">로딩 중...</div>
      </div>
      <button id="toggleBtn" class="btn">전환</button>
    </div>
    <div class="box">
      <div class="row"><span style="font-size:13px;font-weight:700;">원격 전력 프로필</span><span id="profBadge" class="sub" style="margin:0;">--</span></div>
      <div class="seg" id="seg">
        <button data-p="adaptive">자동</button>
        <button data-p="power-saver">절전</button>
        <button data-p="balanced">균형</button>
        <button data-p="performance">고성능</button>
      </div>
      <div class="grid" id="metrics"></div>
    </div>
    <div class="box" id="fanBox" style="display:none;">
      <div class="row">
        <span style="font-size:13px;font-weight:700;">PC 팬 속도 &amp; 제어</span>
        <button id="fanAllAutoBtn" class="fan-btn" style="display:none;">전체 자동</button>
      </div>
      <div class="fan-list" id="fanList"></div>
      <div id="fanNote" class="sub" style="margin:8px 0 0;font-size:12px;display:none;"></div>
    </div>
  </div>
  <script>
    let draggingFanId = null;
    const FAN_MODE_LABELS = { auto: "자동", manual: "수동", full: "최대", readonly: "읽기 전용" };

    async function postFan(fanId, mode, percent) {
      const body = { fan_id: fanId, mode };
      if (typeof percent === "number") body.percent = percent;
      await fetch("/fan", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      refresh();
    }

    function renderFans(p) {
      const fans = Array.isArray(p.fans) ? p.fans : [];
      const fanBox = document.getElementById("fanBox");
      if (fans.length === 0) { fanBox.style.display = "none"; return; }
      fanBox.style.display = "";
      const allAutoBtn = document.getElementById("fanAllAutoBtn");
      const anyManual = fans.some(f => f.writable && f.mode === "manual");
      allAutoBtn.style.display = anyManual ? "" : "none";

      if (draggingFanId) return;
      const list = document.getElementById("fanList");
      list.replaceChildren();
      let needsPerm = false;
      for (const f of fans) {
        if (f.controllable && !f.writable) needsPerm = true;
        const row = document.createElement("div"); row.className = "fan-row";
        const head = document.createElement("div"); head.className = "fan-head";
        const name = document.createElement("span"); name.style.fontWeight = "700"; name.style.fontSize = "13px";
        name.textContent = f.name || f.id;
        const stat = document.createElement("span"); stat.className = "sub"; stat.style.margin = "0";
        const rpmText = typeof f.rpm === "number" ? (f.rpm > 0 ? f.rpm + " RPM" : "정지 (0 RPM)") : "--";
        const pctText = typeof f.percent === "number" ? (" · " + f.percent + "%") : "";
        stat.textContent = rpmText + pctText + " · " + (FAN_MODE_LABELS[f.mode] || f.mode);
        head.append(name, stat);
        row.appendChild(head);

        if (f.controllable && f.writable) {
          const ctrl = document.createElement("div"); ctrl.className = "fan-ctrl";
          const autoBtn = document.createElement("button");
          autoBtn.className = "fan-btn" + (f.mode === "auto" ? " active" : "");
          autoBtn.textContent = "자동";
          autoBtn.addEventListener("click", () => postFan(f.id, "auto"));
          const slider = document.createElement("input");
          slider.type = "range"; slider.min = "0"; slider.max = "100"; slider.step = "5";
          slider.className = "fan-slider";
          slider.value = String(typeof f.percent === "number" ? f.percent : 0);
          const pctLbl = document.createElement("span");
          pctLbl.style.fontSize = "12px"; pctLbl.style.fontWeight = "700"; pctLbl.style.minWidth = "38px"; pctLbl.style.textAlign = "right";
          pctLbl.textContent = slider.value + "%";
          slider.addEventListener("pointerdown", () => { draggingFanId = f.id; });
          slider.addEventListener("touchstart", () => { draggingFanId = f.id; }, { passive: true });
          slider.addEventListener("input", () => { pctLbl.textContent = slider.value + "%"; });
          slider.addEventListener("change", () => {
            draggingFanId = null;
            postFan(f.id, "manual", Number(slider.value));
          });
          slider.addEventListener("pointerup", () => { setTimeout(() => { if (draggingFanId === f.id) draggingFanId = null; }, 200); });
          ctrl.append(autoBtn, slider, pctLbl);
          row.appendChild(ctrl);
        }
        list.appendChild(row);
      }

      const note = document.getElementById("fanNote");
      if (p.fan_failsafe_triggered) {
        note.style.display = "";
        note.textContent = "고온 보호(" + (p.fan_failsafe_temp_c || 85) + "°C)로 팬 제어가 자동으로 복원되었습니다.";
      } else if (needsPerm) {
        note.style.display = "";
        note.textContent = "일부 팬은 hwmon 쓰기 권한(99-away-mode-hwmon.rules)이 필요합니다.";
      } else {
        note.style.display = "none";
      }
    }

    document.getElementById("fanAllAutoBtn").addEventListener("click", () => postFan("all", "auto"));

    async function refresh() {
      const res = await fetch("/status");
      const st = await res.json();
      const isRemote = st.mode === "REMOTE";
      document.getElementById("modeText").textContent = isRemote ? "REMOTE ON (모니터 꺼짐)" : "NORMAL (모니터 켜짐)";
      document.getElementById("reasonText").textContent = "최근 사유: " + (st.last_reason || "--");
      document.getElementById("toggleBtn").textContent = isRemote ? "모니터 켜기" : "모니터 끄기";
      const p = st.power || {};
      document.getElementById("profBadge").textContent = (p.profile || "--") + " (" + (p.profile_mode || "--") + ")";
      document.querySelectorAll("#seg button").forEach(b => b.classList.toggle("active", b.dataset.p === p.profile_mode));
      const box = document.getElementById("metrics");
      box.replaceChildren();
      const add = (l, v) => {
        const d = document.createElement("div"); d.className = "metric";
        const a = document.createElement("div"); a.className = "lbl"; a.textContent = l;
        const b = document.createElement("div"); b.className = "val"; b.textContent = v;
        d.append(a, b); box.appendChild(d);
      };
      if (typeof p.total_power_w === "number") add("본체 전력", p.total_power_w + " W");
      if (typeof p.cpu_power_w === "number") add("CPU RAPL", p.cpu_power_w + " W");
      if (typeof p.gpu_power_w === "number") add("GPU PPT", p.gpu_power_w + " W");
      if (typeof p.cpu_percent === "number") add("CPU", p.cpu_percent + "%");
      if (typeof p.cpu_temp_c === "number") add("CPU 온도", p.cpu_temp_c + "°C");
      if (typeof p.gpu_temp_c === "number") add("GPU 온도", p.gpu_temp_c + "°C");
      const today = p.stats && p.stats.history && p.stats.history.today;
      if (today && typeof today.saved_wh === "number") {
        add("오늘 절감", today.saved_wh.toFixed(1) + " Wh (" + Math.round(today.saved_won || 0) + "원)");
      }
      renderFans(p);
    }
    document.getElementById("toggleBtn").addEventListener("click", async () => {
      await fetch("/state?state=toggle", { method: "POST" });
      refresh();
    });
    document.querySelectorAll("#seg button").forEach(b => b.addEventListener("click", async () => {
      await fetch("/power_profile", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ profile: b.dataset.p }) });
      refresh();
    }));
    refresh();
    setInterval(refresh, 3000);
  </script>
</body>
</html>"##;

pub fn is_ip_allowed(ip: IpAddr, cidrs: &[String]) -> bool {
    let normalized = match ip {
        IpAddr::V6(v6) => v6.to_ipv4_mapped().map(IpAddr::V4).unwrap_or(IpAddr::V6(v6)),
        v4 => v4,
    };
    cidrs.iter().any(|c| {
        c.parse::<IpNet>()
            .map(|net| net.contains(&normalized))
            .unwrap_or(false)
    })
}

fn is_loopback_ip(ip: IpAddr) -> bool {
    match ip {
        IpAddr::V6(v6) => v6.to_ipv4_mapped().map(|v4| v4.is_loopback()).unwrap_or(v6.is_loopback()),
        IpAddr::V4(v4) => v4.is_loopback(),
    }
}

fn constant_time_eq(a: &str, b: &str) -> bool {
    let ab = a.as_bytes();
    let bb = b.as_bytes();
    if ab.len() != bb.len() {
        return false;
    }
    let mut diff = 0u8;
    for (x, y) in ab.iter().zip(bb.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

pub async fn dispatch_request(sm: &Arc<StateManager>, req: &Value, default_reason: &str) -> Value {
    let action = req.get("action").and_then(|v| v.as_str()).unwrap_or("");
    let reason = req.get("reason").and_then(|v| v.as_str()).unwrap_or(default_reason);
    let act = action.trim().to_lowercase();
    if act == "set_fan" {
        let fan_id = req.get("fan_id").and_then(|v| v.as_str()).unwrap_or("");
        let mode = req.get("mode").and_then(|v| v.as_str()).unwrap_or("");
        let percent = req
            .get("percent")
            .and_then(|v| v.as_u64())
            .and_then(|v| u8::try_from(v).ok());
        return match sm.set_fan(fan_id, mode, percent, reason) {
            Ok(st) => st,
            Err(e) => json!({ "error": "fan_control_failed", "message": e.to_string() }),
        };
    }
    let profile = req.get("profile").and_then(|v| v.as_str()).unwrap_or("");
    dispatch_action(sm, action, reason, profile).await
}

pub async fn dispatch_action(
    sm: &Arc<StateManager>,
    action: &str,
    reason: &str,
    profile: &str,
) -> Value {
    let act = action.trim().to_lowercase();
    match act.as_str() {
        "status" => sm.status(),
        "set_power_profile" => match sm.set_power_profile(profile, reason) {
            Ok(st) => st,
            Err(e) => json!({ "error": "invalid_profile", "message": e.to_string() }),
        },
        "on" | "remote" => match sm.set_mode(Mode::REMOTE, reason).await {
            Ok(res) => json!({
                "mode": res.current.as_str(),
                "previous": res.previous.as_str(),
                "changed": res.changed,
                "reason": res.reason,
                "state": "on",
                "timestamp": res.timestamp,
            }),
            Err(e) => json!({ "error": "transition_failed", "message": e.to_string() }),
        },
        "off" | "normal" => match sm.set_mode(Mode::NORMAL, reason).await {
            Ok(res) => json!({
                "mode": res.current.as_str(),
                "previous": res.previous.as_str(),
                "changed": res.changed,
                "reason": res.reason,
                "state": "off",
                "timestamp": res.timestamp,
            }),
            Err(e) => json!({ "error": "transition_failed", "message": e.to_string() }),
        },
        "toggle" => match sm.toggle(reason).await {
            Ok(res) => json!({
                "mode": res.current.as_str(),
                "previous": res.previous.as_str(),
                "changed": res.changed,
                "reason": res.reason,
                "state": if res.current == Mode::REMOTE { "on" } else { "off" },
                "timestamp": res.timestamp,
            }),
            Err(e) => json!({ "error": "transition_failed", "message": e.to_string() }),
        },
        _ => json!({ "error": "invalid_action", "message": "Expected action: status|on|off|toggle|set_power_profile" }),
    }
}

pub struct HttpServerHandle {
    #[allow(dead_code)]
    pub port: u16,
    stop: watch::Sender<bool>,
}

impl HttpServerHandle {
    pub async fn start(cfg: ServerConfig, sm: Arc<StateManager>) -> Result<Self> {
        let addr: SocketAddr = format!("{}:{}", cfg.host, cfg.port).parse()?;
        let listener = TcpListener::bind(addr).await?;
        let port = listener.local_addr()?.port();
        let (stop, mut rx) = watch::channel(false);
        let cfg_arc = Arc::new(cfg);

        info!("HTTP server listening on {}:{}", cfg_arc.host, port);
        tokio::spawn(async move {
            loop {
                tokio::select! {
                    res = listener.accept() => {
                        if let Ok((stream, peer)) = res {
                            let cfg_c = Arc::clone(&cfg_arc);
                            let sm_c = Arc::clone(&sm);
                            tokio::spawn(async move {
                                let _ = handle_http_conn(stream, peer.ip(), &cfg_c, &sm_c).await;
                            });
                        }
                    }
                    _ = rx.changed() => {
                        if *rx.borrow() { break; }
                    }
                }
            }
            info!("HTTP server stopped");
        });
        Ok(Self { port, stop })
    }

    pub fn stop(&self) {
        let _ = self.stop.send(true);
    }
}

async fn write_http_response(stream: &mut TcpStream, status: u16, reason: &str, content_type: &str, body: &[u8]) -> Result<()> {
    let header = format!(
        "HTTP/1.1 {status} {reason}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
        body.len()
    );
    stream.write_all(header.as_bytes()).await?;
    stream.write_all(body).await?;
    Ok(())
}

async fn write_json(stream: &mut TcpStream, status: u16, reason: &str, val: &Value) -> Result<()> {
    let body = serde_json::to_vec(val)?;
    write_http_response(stream, status, reason, "application/json; charset=utf-8", &body).await
}

fn parse_query(raw: &str) -> HashMap<String, String> {
    url::form_urlencoded::parse(raw.as_bytes())
        .into_owned()
        .collect()
}

async fn handle_http_conn(
    mut stream: TcpStream,
    peer_ip: IpAddr,
    cfg: &ServerConfig,
    sm: &Arc<StateManager>,
) -> Result<()> {
    if !is_ip_allowed(peer_ip, &cfg.allowed_cidrs) {
        warn!("Rejected request from disallowed IP: {}", peer_ip);
        return write_json(&mut stream, 403, "Forbidden", &json!({ "error": "forbidden_ip" })).await;
    }

    let mut reader = BufReader::new(&mut stream);
    let mut request_line = String::new();
    if reader.read_line(&mut request_line).await? == 0 {
        return Ok(());
    }
    let parts: Vec<&str> = request_line.trim_end().split_whitespace().collect();
    if parts.len() < 2 {
        return Ok(());
    }
    let method = parts[0].to_uppercase();
    let target = parts[1];

    let mut headers: HashMap<String, String> = HashMap::new();
    loop {
        let mut line = String::new();
        if reader.read_line(&mut line).await? == 0 || line == "\r\n" || line == "\n" {
            break;
        }
        if let Some((k, v)) = line.split_once(':') {
            headers.insert(k.trim().to_lowercase(), v.trim().to_string());
        }
    }

    let content_len = headers
        .get("content-length")
        .and_then(|s| s.parse::<usize>().ok())
        .unwrap_or(0)
        .min(65536);
    let mut body_bytes = vec![0u8; content_len];
    if content_len > 0 {
        reader.read_exact(&mut body_bytes).await?;
    }
    drop(reader);

    let (path, query_str) = target.split_once('?').unwrap_or((target, ""));
    let query = parse_query(query_str);
    let body_json: Value = serde_json::from_slice(&body_bytes).unwrap_or(Value::Null);

    let check_token = |require_always: bool| -> Result<(), (u16, &'static str, Value)> {
        if !require_always && is_loopback_ip(peer_ip) {
            return Ok(());
        }
        if cfg.token.is_empty() || cfg.token == "CHANGE_ME_TO_A_SECURE_RANDOM_TOKEN" {
            return Err((503, "Service Unavailable", json!({ "error": "token_not_configured" })));
        }
        let provided = headers.get("x-token").map(String::as_str).unwrap_or("");
        if provided.is_empty() || !constant_time_eq(provided, &cfg.token) {
            warn!("Unauthorized request from {} (invalid X-Token)", peer_ip);
            return Err((401, "Unauthorized", json!({ "error": "unauthorized" })));
        }
        Ok(())
    };

    match (method.as_str(), path) {
        ("GET", "/ui") => {
            if let Err((code, rsn, val)) = check_token(false) {
                return write_json(&mut stream, code, rsn, &val).await;
            }
            write_http_response(&mut stream, 200, "OK", "text/html; charset=utf-8", LOCAL_UI_HTML.as_bytes()).await
        }
        ("GET", "/status") => {
            if let Err((code, rsn, val)) = check_token(false) {
                return write_json(&mut stream, code, rsn, &val).await;
            }
            write_json(&mut stream, 200, "OK", &sm.status()).await
        }
        ("GET", "/webhook") | ("POST", "/webhook") | ("POST", "/state") => {
            let require_always = path == "/webhook";
            if let Err((code, rsn, val)) = check_token(require_always) {
                return write_json(&mut stream, code, rsn, &val).await;
            }
            let reason = if path == "/webhook" { "webhook" } else { "api" };
            let state_val = query
                .get("state")
                .cloned()
                .or_else(|| body_json.get("state").and_then(|v| v.as_str()).map(str::to_string))
                .unwrap_or_default()
                .trim()
                .to_lowercase();
            if !matches!(state_val.as_str(), "on" | "remote" | "off" | "normal" | "toggle") {
                return write_json(
                    &mut stream,
                    400,
                    "Bad Request",
                    &json!({ "error": "invalid_state", "message": "Expected state=on|off|toggle" }),
                )
                .await;
            }
            let resp = dispatch_action(sm, &state_val, reason, "").await;
            write_json(&mut stream, 200, "OK", &resp).await
        }
        ("POST", "/power_profile") => {
            if let Err((code, rsn, val)) = check_token(false) {
                return write_json(&mut stream, code, rsn, &val).await;
            }
            let profile = query
                .get("profile")
                .cloned()
                .or_else(|| body_json.get("profile").and_then(|v| v.as_str()).map(str::to_string))
                .unwrap_or_default();
            match sm.set_power_profile(&profile, "api") {
                Ok(st) => write_json(&mut stream, 200, "OK", &st).await,
                Err(e) => write_json(&mut stream, 400, "Bad Request", &json!({ "error": "invalid_profile", "message": e.to_string() })).await,
            }
        }
        ("POST", "/fan") => {
            if let Err((code, rsn, val)) = check_token(false) {
                return write_json(&mut stream, code, rsn, &val).await;
            }
            let fan_id = query
                .get("fan_id")
                .cloned()
                .or_else(|| body_json.get("fan_id").and_then(|v| v.as_str()).map(str::to_string))
                .unwrap_or_default();
            let mode = query
                .get("mode")
                .cloned()
                .or_else(|| body_json.get("mode").and_then(|v| v.as_str()).map(str::to_string))
                .unwrap_or_default();
            let percent = query
                .get("percent")
                .and_then(|s| s.parse::<u8>().ok())
                .or_else(|| {
                    body_json
                        .get("percent")
                        .and_then(|v| v.as_u64())
                        .and_then(|v| u8::try_from(v).ok())
                });
            match sm.set_fan(&fan_id, &mode, percent, "api") {
                Ok(st) => write_json(&mut stream, 200, "OK", &st).await,
                Err(e) => write_json(&mut stream, 400, "Bad Request", &json!({ "error": "fan_control_failed", "message": e.to_string() })).await,
            }
        }
        _ => write_json(&mut stream, 404, "Not Found", &json!({ "error": "not_found" })).await,
    }
}

#[cfg(unix)]
pub struct UnixServerHandle {
    socket_path: PathBuf,
    stop: watch::Sender<bool>,
}

#[cfg(unix)]
impl UnixServerHandle {
    pub async fn start(socket_path: PathBuf, sm: Arc<StateManager>) -> Result<Self> {
        use std::os::unix::fs::PermissionsExt;
        use tokio::net::UnixListener;

        if let Some(parent) = socket_path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        if socket_path.exists() {
            let _ = std::fs::remove_file(&socket_path);
        }
        let listener = UnixListener::bind(&socket_path)?;
        let _ = std::fs::set_permissions(&socket_path, std::fs::Permissions::from_mode(0o600));
        info!("Unix control socket listening on {}", socket_path.display());

        let (stop, mut rx) = watch::channel(false);
        tokio::spawn(async move {
            loop {
                tokio::select! {
                    res = listener.accept() => {
                        if let Ok((mut stream, _)) = res {
                            let sm_c = Arc::clone(&sm);
                            tokio::spawn(async move {
                                let mut reader = BufReader::new(&mut stream);
                                let mut line = String::new();
                                if reader.read_line(&mut line).await.unwrap_or(0) > 0 {
                                    let resp = match serde_json::from_str::<Value>(line.trim()) {
                                        Ok(req) => dispatch_request(&sm_c, &req, "cli_ssh").await,
                                        Err(e) => json!({ "error": "bad_request", "message": e.to_string() }),
                                    };
                                    drop(reader);
                                    let mut out = serde_json::to_vec(&resp).unwrap_or_default();
                                    out.push(b'\n');
                                    let _ = stream.write_all(&out).await;
                                }
                            });
                        }
                    }
                    _ = rx.changed() => {
                        if *rx.borrow() { break; }
                    }
                }
            }
            info!("Unix control socket stopped");
        });

        Ok(Self { socket_path, stop })
    }

    pub fn stop(&self) {
        let _ = self.stop.send(true);
        if self.socket_path.exists() {
            let _ = std::fs::remove_file(&self.socket_path);
        }
    }
}

#[cfg(unix)]
pub async fn send_unix_payload(socket_path: &Path, payload: &Value) -> Result<Value> {
    use tokio::net::UnixStream;
    let mut stream = UnixStream::connect(socket_path).await?;
    let mut bytes = serde_json::to_vec(payload)?;
    bytes.push(b'\n');
    stream.write_all(&bytes).await?;
    let mut reader = BufReader::new(stream);
    let mut line = String::new();
    reader.read_line(&mut line).await?;
    Ok(serde_json::from_str(line.trim())?)
}

#[cfg(unix)]
#[allow(dead_code)]
pub async fn send_unix_command(socket_path: &Path, action: &str, reason: &str, profile: &str) -> Result<Value> {
    let mut payload = json!({ "action": action, "reason": reason });
    if !profile.is_empty() {
        payload["profile"] = json!(profile);
    }
    send_unix_payload(socket_path, &payload).await
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::display::MockDisplayBackend;
    use crate::power::MockPowerManager;

    #[test]
    fn ip_allowlist_checks_v4_and_v4_mapped() {
        let cidrs = vec!["127.0.0.0/8".into(), "100.64.0.0/10".into()];
        assert!(is_ip_allowed("127.0.0.1".parse().unwrap(), &cidrs));
        assert!(is_ip_allowed("::ffff:127.0.0.1".parse().unwrap(), &cidrs));
        assert!(is_ip_allowed("100.80.12.34".parse().unwrap(), &cidrs));
        assert!(!is_ip_allowed("8.8.8.8".parse().unwrap(), &cidrs));
    }

    #[tokio::test]
    async fn http_server_handles_status_and_power_profile() {
        let disp = Arc::new(MockDisplayBackend::default());
        let pwr = Arc::new(MockPowerManager::default());
        let sm = StateManager::new(disp, pwr, Mode::NORMAL);
        let cfg = ServerConfig {
            host: "127.0.0.1".into(),
            port: 0,
            token: "tok123".into(),
            ..Default::default()
        };
        let srv = HttpServerHandle::start(cfg, sm).await.unwrap();
        let client = reqwest::Client::new();
        let st: Value = client
            .get(format!("http://127.0.0.1:{}/status", srv.port))
            .send()
            .await
            .unwrap()
            .json()
            .await
            .unwrap();
        assert_eq!(st["mode"], "NORMAL");

        let st2: Value = client
            .post(format!("http://127.0.0.1:{}/power_profile", srv.port))
            .json(&json!({"profile": "power-saver"}))
            .send()
            .await
            .unwrap()
            .json()
            .await
            .unwrap();
        assert_eq!(st2["power"]["profile_mode"], "power-saver");

        let st3: Value = client
            .post(format!("http://127.0.0.1:{}/fan", srv.port))
            .json(&json!({"fan_id": "amdgpu:1", "mode": "manual", "percent": 65}))
            .send()
            .await
            .unwrap()
            .json()
            .await
            .unwrap();
        assert_eq!(st3["power"]["fans"][0]["mode"], "manual");
        assert_eq!(st3["power"]["fans"][0]["percent"], 65);

        let st4: Value = client
            .post(format!("http://127.0.0.1:{}/fan", srv.port))
            .json(&json!({"fan_id": "amdgpu:1", "mode": "auto"}))
            .send()
            .await
            .unwrap()
            .json()
            .await
            .unwrap();
        assert_eq!(st4["power"]["fans"][0]["mode"], "auto");
        srv.stop();
    }
}

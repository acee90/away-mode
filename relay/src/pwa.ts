export const PWA_MANIFEST = JSON.stringify({
  name: "Away Mode Remote",
  short_name: "Away Mode",
  start_url: "/",
  display: "standalone",
  background_color: "#0f172a",
  theme_color: "#0f172a",
  icons: [
    {
      src: "/icon.svg",
      sizes: "any",
      type: "image/svg+xml",
    },
  ],
});

export const PWA_ICON_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none">
  <rect width="64" height="64" rx="16" fill="#0f172a"/>
  <rect x="10" y="14" width="44" height="30" rx="4" stroke="#38bdf8" stroke-width="4"/>
  <path d="M24 52h16M32 44v8" stroke="#38bdf8" stroke-width="4" stroke-linecap="round"/>
  <circle cx="32" cy="29" r="5" fill="#22c55e"/>
</svg>`;

export const PWA_HTML = `<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
  <meta name="theme-color" content="#0f172a" />
  <link rel="manifest" href="/manifest.json" />
  <link rel="icon" href="/icon.svg" type="image/svg+xml" />
  <title>Away Mode Remote</title>
  <style>
    :root { --bg: #0f172a; --card: #1e293b; --text: #f8fafc; --muted: #94a3b8; --accent: #38bdf8; --ok: #22c55e; --warn: #f59e0b; --danger: #ef4444; }
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    body { margin: 0; min-height: 100vh; background: var(--bg); color: var(--text); display: flex; align-items: center; justify-content: center; padding: 20px; }
    .card { width: 100%; max-width: 400px; background: var(--card); border-radius: 20px; padding: 24px; box-shadow: 0 20px 50px rgba(0,0,0,.4); }
    h1 { margin: 0 0 6px; font-size: 22px; }
    .sub { color: var(--muted); font-size: 13px; margin-bottom: 20px; }
    .badge { display: inline-flex; align-items: center; gap: 8px; padding: 6px 12px; border-radius: 999px; font-size: 13px; font-weight: 600; background: rgba(255,255,255,.07); margin-bottom: 16px; }
    .dot { width: 9px; height: 9px; border-radius: 50%; background: var(--muted); }
    .dot.online { background: var(--ok); }
    .dot.offline { background: var(--danger); }
    .mode-box { text-align: center; padding: 24px 16px; border-radius: 14px; background: rgba(15,23,42,.6); margin-bottom: 18px; }
    .mode-val { font-size: 28px; font-weight: 800; letter-spacing: 1px; }
    .mode-desc { color: var(--muted); font-size: 13px; margin-top: 6px; }
    .btn { width: 100%; border: 0; border-radius: 12px; padding: 14px; font-size: 16px; font-weight: 700; cursor: pointer; margin-bottom: 10px; transition: opacity .15s; }
    .btn:disabled { opacity: .45; cursor: not-allowed; }
    .btn-remote { background: var(--accent); color: #0f172a; }
    .btn-normal { background: var(--ok); color: #0f172a; }
    .btn-ghost { background: rgba(255,255,255,.08); color: var(--text); font-size: 13px; padding: 10px; }
    input { width: 100%; padding: 14px; border-radius: 12px; border: 1px solid rgba(255,255,255,.15); background: #0f172a; color: var(--text); font-size: 20px; text-align: center; letter-spacing: 3px; margin-bottom: 12px; }
    .err { color: #fca5a5; font-size: 13px; min-height: 18px; margin-bottom: 8px; text-align: center; }
    .hidden { display: none; }
  </style>
</head>
<body>
  <div class="card">
    <h1>Away Mode</h1>
    <div class="sub">Ubuntu 원격 모니터 &amp; 절전 제어</div>

    <div id="pairView">
      <div class="sub">우분투에서 <code>away-mode pair</code> 실행 후 6자리 코드를 입력하세요.</div>
      <input id="codeInput" type="text" placeholder="482-910" maxlength="7" autocomplete="off" />
      <div id="pairErr" class="err"></div>
      <button id="pairBtn" class="btn btn-remote">PC 연결하기</button>
    </div>

    <div id="ctrlView" class="hidden">
      <div class="badge"><span id="connDot" class="dot"></span><span id="connText">연결 중...</span></div>
      <div class="mode-box">
        <div id="modeVal" class="mode-val">--</div>
        <div id="modeDesc" class="mode-desc">상태를 불러오는 중...</div>
      </div>
      <button id="monitorOffBtn" class="btn btn-remote" disabled>모니터 끄기</button>
      <button id="monitorOnBtn" class="btn btn-normal" disabled>모니터 켜기</button>
      <button id="unpairBtn" class="btn btn-ghost">연결 해제</button>
    </div>
  </div>

  <script>
    const STORAGE_KEY = "away_mode_pairing_v1";
    const pairView = document.getElementById("pairView");
    const ctrlView = document.getElementById("ctrlView");
    const codeInput = document.getElementById("codeInput");
    const pairErr = document.getElementById("pairErr");
    const pairBtn = document.getElementById("pairBtn");
    const connDot = document.getElementById("connDot");
    const connText = document.getElementById("connText");
    const modeVal = document.getElementById("modeVal");
    const modeDesc = document.getElementById("modeDesc");
    const monitorOffBtn = document.getElementById("monitorOffBtn");
    const monitorOnBtn = document.getElementById("monitorOnBtn");
    const unpairBtn = document.getElementById("unpairBtn");

    let ws = null;
    let pairing = null;

    function loadPairing() {
      try { return JSON.parse(localStorage.getItem(STORAGE_KEY) || "null"); } catch { return null; }
    }

    async function claimCode(rawCode) {
      pairErr.textContent = "";
      pairBtn.disabled = true;
      try {
        const res = await fetch("/api/pair/claim", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code: rawCode.trim() }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "페어링 실패");
        localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
        history.replaceState({}, "", "/");
        startControl(data);
      } catch (e) {
        pairErr.textContent = e.message;
      } finally {
        pairBtn.disabled = false;
      }
    }

    function updateUI(state) {
      const online = Boolean(state.deviceOnline);
      connDot.className = "dot " + (online ? "online" : "offline");
      connText.textContent = online ? "PC 온라인" : "PC 오프라인 · 마지막 상태";
      const awaitingFirstReport = state.mode === "NORMAL" && state.lastReason === "unknown" && !state.lastChangedAt;
      const mode = awaitingFirstReport ? null : state.mode;
      monitorOffBtn.disabled = !online || mode !== "NORMAL";
      monitorOnBtn.disabled = !online || mode !== "REMOTE";
      if (mode === "REMOTE") {
        modeVal.textContent = "모니터 OFF";
        modeVal.style.color = "var(--accent)";
        modeDesc.textContent = "가상 화면 사용";
      } else if (mode === "NORMAL") {
        modeVal.textContent = "모니터 ON";
        modeVal.style.color = "var(--ok)";
        modeDesc.textContent = "PC 모니터 사용";
      } else {
        modeVal.textContent = online ? "상태 확인 중" : "받은 상태 없음";
        modeVal.style.color = "var(--muted)";
        modeDesc.textContent = "상태 동기화 대기 중";
      }
    }

    function connectWS() {
      if (!pairing) return;
      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      const url = proto + "//" + location.host + "/ws/client?device_id=" + encodeURIComponent(pairing.deviceId) + "&token=" + encodeURIComponent(pairing.clientToken);
      ws = new WebSocket(url);
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === "state") updateUI(msg);
        } catch {}
      };
      ws.onclose = () => {
        connDot.className = "dot offline";
        connText.textContent = "릴레이 재연결 중...";
        monitorOffBtn.disabled = true;
        monitorOnBtn.disabled = true;
        setTimeout(() => { if (pairing) connectWS(); }, 2500);
      };
    }

    function sendCommand(action) {
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "command", action }));
      }
    }

    function startControl(data) {
      pairing = data;
      pairView.classList.add("hidden");
      ctrlView.classList.remove("hidden");
      connectWS();
    }

    pairBtn.addEventListener("click", () => claimCode(codeInput.value));
    monitorOffBtn.addEventListener("click", () => sendCommand("on"));
    monitorOnBtn.addEventListener("click", () => sendCommand("off"));
    unpairBtn.addEventListener("click", () => {
      localStorage.removeItem(STORAGE_KEY);
      pairing = null;
      if (ws) ws.close();
      ctrlView.classList.add("hidden");
      pairView.classList.remove("hidden");
    });

    const saved = loadPairing();
    if (saved) {
      startControl(saved);
    }
  </script>
</body>
</html>`;

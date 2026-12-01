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
    :root {
      --bg: #0b1120;
      --card: #151f32;
      --card2: #0f172a;
      --border: rgba(148, 163, 184, 0.14);
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --ok: #22c55e;
      --warn: #f59e0b;
      --danger: #ef4444;
    }
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    body {
      margin: 0;
      min-height: 100vh;
      background: radial-gradient(circle at top, #162238 0%, var(--bg) 60%);
      color: var(--text);
      display: flex;
      justify-content: center;
      padding: 18px 14px 36px;
    }
    .shell { width: 100%; max-width: 480px; display: flex; flex-direction: column; gap: 14px; }
    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 20px;
      padding: 20px;
      box-shadow: 0 18px 44px rgba(0, 0, 0, .35);
    }
    .topbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
    .brand { display: flex; align-items: center; gap: 10px; }
    .brand h1 { margin: 0; font-size: 20px; font-weight: 800; letter-spacing: -0.3px; }
    .sub { color: var(--muted); font-size: 13px; line-height: 1.45; }
    .room-bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
    .room-title { display: flex; align-items: center; gap: 8px; font-size: 15px; font-weight: 700; }
    .room-actions { display: flex; gap: 6px; flex-wrap: wrap; }
    .chip-row { display: flex; gap: 8px; overflow-x: auto; padding-bottom: 4px; margin-top: 12px; }
    .chip {
      border: 1px solid var(--border);
      background: var(--card2);
      color: var(--muted);
      border-radius: 999px;
      padding: 7px 14px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      white-space: nowrap;
      transition: all .15s;
    }
    .chip.active { background: rgba(56, 189, 248, .18); color: var(--accent); border-color: rgba(56, 189, 248, .55); }
    .badge {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 6px 12px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 600;
      background: rgba(255, 255, 255, .06);
    }
    .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--muted); }
    .dot.online { background: var(--ok); box-shadow: 0 0 8px rgba(34, 197, 94, .7); }
    .dot.offline { background: var(--danger); }
    .dot.retrying { background: var(--warn); }
    .mode-box {
      text-align: center;
      padding: 24px 16px;
      border-radius: 16px;
      background: var(--card2);
      border: 1px solid var(--border);
      margin: 14px 0;
    }
    .mode-val { font-size: 30px; font-weight: 800; letter-spacing: 0.5px; }
    .mode-desc { color: var(--muted); font-size: 13px; margin-top: 6px; }
    .mode-meta { color: var(--muted); font-size: 12px; margin-top: 8px; }
    .btn-row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
    .btn {
      width: 100%;
      border: 0;
      border-radius: 12px;
      padding: 13px 14px;
      font-size: 15px;
      font-weight: 700;
      cursor: pointer;
      transition: opacity .15s, transform .08s;
    }
    .btn:active:not(:disabled) { transform: scale(0.98); }
    .btn:disabled { opacity: .4; cursor: not-allowed; }
    .btn-remote { background: var(--accent); color: #0b1120; }
    .btn-normal { background: var(--ok); color: #0b1120; }
    .btn-sm {
      width: auto;
      padding: 6px 11px;
      font-size: 12px;
      font-weight: 600;
      border-radius: 9px;
      background: rgba(255, 255, 255, .07);
      color: var(--text);
      border: 1px solid var(--border);
      cursor: pointer;
    }
    .btn-sm:hover { background: rgba(255, 255, 255, .12); }
    .btn-danger { color: #fca5a5; border-color: rgba(239, 68, 68, .3); }
    .section-hdr { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
    .section-title { font-size: 14px; font-weight: 700; color: var(--text); }
    .pill {
      font-size: 11px;
      font-weight: 700;
      padding: 4px 9px;
      border-radius: 999px;
      background: rgba(56, 189, 248, .15);
      color: var(--accent);
    }
    .metrics { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
    .metric {
      background: var(--card2);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 10px;
      text-align: center;
    }
    .metric-label { font-size: 11px; color: var(--muted); }
    .metric-val { font-size: 16px; font-weight: 700; margin-top: 4px; font-variant-numeric: tabular-nums; }
    .bars { display: grid; grid-template-columns: repeat(7, 1fr); gap: 6px; align-items: end; height: 74px; margin-top: 12px; }
    .bar-col { display: flex; flex-direction: column; align-items: center; gap: 4px; height: 100%; justify-content: flex-end; }
    .bar-fill { width: 100%; max-width: 24px; border-radius: 6px 6px 2px 2px; background: var(--accent); min-height: 3px; }
    .bar-lbl { font-size: 10px; color: var(--muted); }
    input[type="text"] {
      width: 100%;
      padding: 14px;
      border-radius: 12px;
      border: 1px solid var(--border);
      background: var(--card2);
      color: var(--text);
      font-size: 20px;
      text-align: center;
      letter-spacing: 3px;
      margin: 12px 0;
    }
    .err { color: #fca5a5; font-size: 13px; min-height: 18px; margin-bottom: 8px; text-align: center; }
    .notice {
      font-size: 12px;
      color: var(--muted);
      background: rgba(255, 255, 255, .04);
      border-radius: 12px;
      padding: 10px 12px;
      text-align: center;
      line-height: 1.45;
    }
    .hidden { display: none !important; }
    .footer-actions { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-top: 12px; flex-wrap: wrap; }
  </style>
</head>
<body>
  <div class="shell">
    <div class="card">
      <div class="topbar">
        <div class="brand">
          <img src="/icon.svg" width="28" height="28" alt="" />
          <div>
            <h1>Away Mode</h1>
            <div class="sub">원격 모니터 · 절전 제어 (Room 격리)</div>
          </div>
        </div>
        <button id="headerAddBtn" class="btn-sm hidden">+ PC 추가</button>
      </div>

      <div id="pairView">
        <div class="sub" style="margin-top:14px;">
          우분투/윈도우 PC에서 <code>away-mode pair</code> 실행 후 QR을 스캔하거나 6자리 코드를 입력하세요.
        </div>
        <input id="codeInput" type="text" inputmode="numeric" placeholder="482-910" maxlength="7" autocomplete="off" />
        <div id="pairErr" class="err"></div>
        <button id="pairBtn" class="btn btn-remote">PC 연결하기</button>
        <button id="pairCancelBtn" class="btn-sm hidden" style="margin-top:10px;width:100%;">취소</button>
      </div>

      <div id="roomView" class="hidden" style="margin-top:14px;">
        <div class="room-bar">
          <div class="room-title">
            <span id="roomNameText">내 작업실</span>
            <button id="renameRoomBtn" class="btn-sm" title="방 이름 변경">이름</button>
          </div>
          <div class="room-actions">
            <button id="shareRoomBtn" class="btn-sm">방 공유 링크</button>
            <button id="leaveRoomBtn" class="btn-sm btn-danger">방 나가기</button>
          </div>
        </div>
        <div id="deviceChips" class="chip-row"></div>
      </div>
    </div>

    <div id="ctrlCard" class="card hidden">
      <div class="topbar">
        <div class="badge"><span id="connDot" class="dot"></span><span id="connText">연결 중...</span></div>
        <div id="selectedPcName" class="sub" style="font-weight:700;color:var(--text);"></div>
      </div>

      <div class="mode-box">
        <div id="modeVal" class="mode-val">--</div>
        <div id="modeDesc" class="mode-desc">상태를 불러오는 중...</div>
        <div id="modeMeta" class="mode-meta"></div>
      </div>

      <div class="btn-row">
        <button id="monitorOffBtn" class="btn btn-remote" disabled>모니터 끄기</button>
        <button id="monitorOnBtn" class="btn btn-normal" disabled>모니터 켜기</button>
      </div>

      <div class="footer-actions">
        <button id="renamePcBtn" class="btn-sm">PC 이름 변경</button>
        <button id="unpairPcBtn" class="btn-sm btn-danger">이 PC 연결 해제</button>
      </div>
    </div>

    <div id="powerCard" class="card hidden">
      <div class="section-hdr">
        <span class="section-title">전력 · 온도 상태</span>
        <span id="powerProfilePill" class="pill">--</span>
      </div>
      <div id="powerMetrics" class="metrics"></div>
    </div>

    <div id="usageCard" class="card hidden">
      <div class="section-hdr">
        <span class="section-title">모니터 절약 기록</span>
        <span id="usageTodaySummary" class="sub"></span>
      </div>
      <div id="usageMetrics" class="metrics"></div>
      <div id="usageBars" class="bars"></div>
    </div>

    <div class="notice">
      이 웹 UI는 브라우저만 있으면 어디서든 여러 PC를 Room 단위로 제어할 수 있습니다.<br />
      위치 기반 자동 OFF/ON(지오펜스)은 iOS 앱 전용 기능입니다.
    </div>
  </div>

  <script>
    const ROOM_KEY = "away_mode_room_v2";
    const LEGACY_KEY = "away_mode_pairing_v1";

    const pairView = document.getElementById("pairView");
    const pairCancelBtn = document.getElementById("pairCancelBtn");
    const roomView = document.getElementById("roomView");
    const headerAddBtn = document.getElementById("headerAddBtn");
    const ctrlCard = document.getElementById("ctrlCard");
    const powerCard = document.getElementById("powerCard");
    const usageCard = document.getElementById("usageCard");
    const codeInput = document.getElementById("codeInput");
    const pairErr = document.getElementById("pairErr");
    const pairBtn = document.getElementById("pairBtn");
    const roomNameText = document.getElementById("roomNameText");
    const renameRoomBtn = document.getElementById("renameRoomBtn");
    const shareRoomBtn = document.getElementById("shareRoomBtn");
    const leaveRoomBtn = document.getElementById("leaveRoomBtn");
    const deviceChips = document.getElementById("deviceChips");
    const connDot = document.getElementById("connDot");
    const connText = document.getElementById("connText");
    const selectedPcName = document.getElementById("selectedPcName");
    const modeVal = document.getElementById("modeVal");
    const modeDesc = document.getElementById("modeDesc");
    const modeMeta = document.getElementById("modeMeta");
    const monitorOffBtn = document.getElementById("monitorOffBtn");
    const monitorOnBtn = document.getElementById("monitorOnBtn");
    const renamePcBtn = document.getElementById("renamePcBtn");
    const unpairPcBtn = document.getElementById("unpairPcBtn");
    const powerProfilePill = document.getElementById("powerProfilePill");
    const powerMetrics = document.getElementById("powerMetrics");
    const usageTodaySummary = document.getElementById("usageTodaySummary");
    const usageMetrics = document.getElementById("usageMetrics");
    const usageBars = document.getElementById("usageBars");

    let roomAuth = null; // { roomId, roomToken }
    let roomData = null; // { roomId, name, devices: [{ deviceId, name, clientToken }] }
    let selectedDeviceId = null;
    let activeWs = null;
    let reconnectTimer = null;
    let currentState = null;

    const REASON_LABELS = {
      boot_init: "PC 서비스 시작",
      daemon_shutdown: "PC 서비스 종료",
      gui: "PC에서 변경",
      tray: "PC 트레이에서 변경",
      relay: "원격 요청",
      webhook: "외부 앱 요청",
      api: "외부 API 요청",
      client: "수동 조작",
      cli: "터미널 조작",
      cli_ssh: "SSH 조작",
      manual: "수동 조작",
      toggle: "토글 조작",
      failsafe_mouse_right_click: "마우스 우클릭 복구",
      failsafe_keyboard_esc: "ESC 키로 복구",
      failsafe_keyboard_shortcut: "단축키로 복구",
      display_woke_to_normal: "물리 입력으로 복귀",
    };

    const PROFILE_LABELS = {
      "power-saver": "절전",
      balanced: "균형",
      performance: "고성능",
    };

    function saveRoomAuth(auth) {
      roomAuth = auth;
      if (auth) localStorage.setItem(ROOM_KEY, JSON.stringify(auth));
      else localStorage.removeItem(ROOM_KEY);
    }

    function loadRoomAuth() {
      try { return JSON.parse(localStorage.getItem(ROOM_KEY) || "null"); } catch { return null; }
    }

    async function apiJson(path, opts = {}) {
      const headers = { ...(opts.headers || {}) };
      if (opts.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
      if (opts.token) headers["Authorization"] = "Bearer " + opts.token;
      const res = await fetch(path, { method: opts.method || "GET", headers, body: opts.body });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const err = new Error(data.error || ("요청 실패 (" + res.status + ")"));
        err.status = res.status;
        throw err;
      }
      return data;
    }

    async function ensureRoom() {
      if (roomAuth && roomAuth.roomId && roomAuth.roomToken) return roomAuth;
      const created = await apiJson("/api/rooms", { method: "POST", body: JSON.stringify({ name: "내 작업실" }) });
      const auth = { roomId: created.roomId, roomToken: created.roomToken };
      saveRoomAuth(auth);
      roomData = { roomId: created.roomId, name: created.name, devices: created.devices || [] };
      return auth;
    }

    async function addDeviceToRoom(claim) {
      const auth = await ensureRoom();
      const res = await apiJson("/api/rooms/" + encodeURIComponent(auth.roomId) + "/devices", {
        method: "POST",
        token: auth.roomToken,
        body: JSON.stringify({
          deviceId: claim.deviceId,
          clientToken: claim.clientToken,
          name: claim.deviceName || "",
        }),
      });
      if (!roomData) roomData = { roomId: auth.roomId, name: "내 작업실", devices: [] };
      roomData.devices = res.devices || [];
      selectedDeviceId = claim.deviceId;
      history.replaceState({}, "", "/room/" + encodeURIComponent(auth.roomId));
      renderRoom();
    }

    async function migrateLegacyIfNeeded() {
      if (loadRoomAuth()) return;
      let legacy = null;
      try { legacy = JSON.parse(localStorage.getItem(LEGACY_KEY) || "null"); } catch {}
      if (!legacy || !legacy.deviceId || !legacy.clientToken) return;
      try {
        await addDeviceToRoom(legacy);
        localStorage.removeItem(LEGACY_KEY);
      } catch {}
    }

    async function claimPairing(payload) {
      pairErr.textContent = "";
      pairBtn.disabled = true;
      try {
        const claim = await apiJson("/api/pair/claim", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        await addDeviceToRoom(claim);
        codeInput.value = "";
        showPairModal(false);
        connectSelected();
      } catch (e) {
        pairErr.textContent = e.message;
        showPairModal(true);
      } finally {
        pairBtn.disabled = false;
      }
    }

    function showPairModal(show) {
      if (show) {
        pairView.classList.remove("hidden");
        pairCancelBtn.classList.toggle("hidden", !(roomData && roomData.devices && roomData.devices.length > 0));
      } else {
        pairView.classList.add("hidden");
      }
    }

    function getSelectedDevice() {
      if (!roomData || !roomData.devices) return null;
      return roomData.devices.find((d) => d.deviceId === selectedDeviceId) || roomData.devices[0] || null;
    }

    function renderRoom() {
      if (!roomData) {
        roomView.classList.add("hidden");
        headerAddBtn.classList.add("hidden");
        ctrlCard.classList.add("hidden");
        powerCard.classList.add("hidden");
        usageCard.classList.add("hidden");
        showPairModal(true);
        return;
      }
      roomView.classList.remove("hidden");
      headerAddBtn.classList.remove("hidden");
      roomNameText.textContent = roomData.name || "내 작업실";

      deviceChips.replaceChildren();
      const devices = roomData.devices || [];
      if (devices.length === 0) {
        ctrlCard.classList.add("hidden");
        powerCard.classList.add("hidden");
        usageCard.classList.add("hidden");
        showPairModal(true);
        return;
      }
      if (!devices.some((d) => d.deviceId === selectedDeviceId)) {
        selectedDeviceId = devices[0].deviceId;
      }

      for (const dev of devices) {
        const btn = document.createElement("button");
        btn.className = "chip" + (dev.deviceId === selectedDeviceId ? " active" : "");
        btn.textContent = dev.name || ("PC · " + dev.deviceId.slice(-4));
        btn.addEventListener("click", () => {
          if (selectedDeviceId === dev.deviceId) return;
          selectedDeviceId = dev.deviceId;
          renderRoom();
          connectSelected();
        });
        deviceChips.appendChild(btn);
      }

      const active = getSelectedDevice();
      selectedPcName.textContent = active ? active.name : "";
      ctrlCard.classList.remove("hidden");
      showPairModal(false);
    }

    function makeMetric(label, value) {
      const box = document.createElement("div");
      box.className = "metric";
      const lbl = document.createElement("div");
      lbl.className = "metric-label";
      lbl.textContent = label;
      const val = document.createElement("div");
      val.className = "metric-val";
      val.textContent = value;
      box.append(lbl, val);
      return box;
    }

    function renderPower(power) {
      if (!power || typeof power !== "object") {
        powerCard.classList.add("hidden");
        return;
      }
      powerCard.classList.remove("hidden");
      const prof = PROFILE_LABELS[power.profile] || power.profile || "--";
      const modeTag = power.profile_mode === "adaptive" ? " · 자동" : "";
      powerProfilePill.textContent = prof + modeTag;

      powerMetrics.replaceChildren();
      if (typeof power.cpu_percent === "number") powerMetrics.appendChild(makeMetric("CPU", power.cpu_percent.toFixed(1) + "%"));
      if (typeof power.mem_used_percent === "number") powerMetrics.appendChild(makeMetric("RAM", power.mem_used_percent.toFixed(1) + "%"));
      if (typeof power.cpu_temp_c === "number") powerMetrics.appendChild(makeMetric("CPU 온도", power.cpu_temp_c.toFixed(1) + "°C"));
      if (typeof power.gpu_temp_c === "number") powerMetrics.appendChild(makeMetric("GPU 온도", power.gpu_temp_c.toFixed(1) + "°C"));
      if (typeof power.gpu_power_w === "number") powerMetrics.appendChild(makeMetric("GPU 전력", power.gpu_power_w.toFixed(1) + "W"));
    }

    function formatDuration(sec) {
      const s = Math.max(0, Math.floor(sec));
      const h = Math.floor(s / 3600);
      const m = Math.floor((s % 3600) / 60);
      if (h > 0) return h + "시간 " + m + "분";
      if (m > 0) return m + "분";
      return s + "초";
    }

    function renderUsage(usage, online) {
      if (!usage || !Array.isArray(usage.periods)) {
        usageCard.classList.add("hidden");
        return;
      }
      usageCard.classList.remove("hidden");
      const now = Date.now();
      const dayStart = new Date();
      dayStart.setHours(0, 0, 0, 0);
      const periods = usage.periods.slice();
      if (online && usage.activeSince) {
        periods.push([usage.activeSince, now]);
      }

      function sumRange(startMs, endMs) {
        let total = 0;
        for (const p of periods) {
          const a = Math.max(startMs, p[0]);
          const b = Math.min(endMs, p[1]);
          if (b > a) total += (b - a) / 1000;
        }
        return total;
      }

      const todaySec = sumRange(dayStart.getTime(), now);
      const wh = (todaySec / 3600) * 30;
      const won = Math.round((wh / 1000) * 200);
      usageTodaySummary.textContent = "오늘 " + formatDuration(todaySec);

      usageMetrics.replaceChildren(
        makeMetric("오늘 OFF", formatDuration(todaySec)),
        makeMetric("절약 전력", wh < 1 && todaySec > 0 ? "< 1 Wh" : Math.round(wh) + " Wh"),
        makeMetric("예상 절감", won < 1 && todaySec > 0 ? "< 1원" : won + "원"),
      );

      const days = [];
      let maxSec = 1;
      for (let i = 6; i >= 0; i--) {
        const d = new Date(dayStart.getTime() - i * 86400000);
        const s = sumRange(d.getTime(), d.getTime() + 86400000);
        if (s > maxSec) maxSec = s;
        days.push({ label: (d.getMonth() + 1) + "/" + d.getDate(), sec: s });
      }
      usageBars.replaceChildren();
      for (const item of days) {
        const col = document.createElement("div");
        col.className = "bar-col";
        const fill = document.createElement("div");
        fill.className = "bar-fill";
        const pct = item.sec > 0 ? Math.max(8, Math.round((item.sec / maxSec) * 100)) : 4;
        fill.style.height = pct + "%";
        fill.style.opacity = item.sec > 0 ? "1" : "0.2";
        const lbl = document.createElement("div");
        lbl.className = "bar-lbl";
        lbl.textContent = item.label;
        col.append(fill, lbl);
        usageBars.appendChild(col);
      }
    }

    function updateUI(state) {
      currentState = state;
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
        modeDesc.textContent = "절전 / 원격 작업 모드";
      } else if (mode === "NORMAL") {
        modeVal.textContent = "모니터 ON";
        modeVal.style.color = "var(--ok)";
        modeDesc.textContent = "PC 모니터 사용 중";
      } else {
        modeVal.textContent = online ? "상태 확인 중" : "받은 상태 없음";
        modeVal.style.color = "var(--muted)";
        modeDesc.textContent = "상태 동기화 대기 중";
      }

      const reasonText = REASON_LABELS[state.lastReason] || "";
      const timeText = state.lastChangedAt ? new Date(state.lastChangedAt).toLocaleString("ko-KR") : "";
      modeMeta.textContent = [reasonText, timeText].filter(Boolean).join(" · ");

      renderPower(state.power);
      renderUsage(state.usage, online);
    }

    function disconnectWS() {
      if (reconnectTimer) {
        clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      if (activeWs) {
        const old = activeWs;
        activeWs = null;
        try { old.close(); } catch {}
      }
    }

    function connectSelected() {
      disconnectWS();
      currentState = null;
      const dev = getSelectedDevice();
      if (!dev) return;

      connDot.className = "dot retrying";
      connText.textContent = "연결 중...";
      modeVal.textContent = "--";
      modeDesc.textContent = "상태를 불러오는 중...";
      modeMeta.textContent = "";
      monitorOffBtn.disabled = true;
      monitorOnBtn.disabled = true;
      powerCard.classList.add("hidden");
      usageCard.classList.add("hidden");

      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      const url = proto + "//" + location.host + "/ws/client?device_id=" + encodeURIComponent(dev.deviceId) + "&token=" + encodeURIComponent(dev.clientToken);
      const ws = new WebSocket(url);
      activeWs = ws;

      ws.onmessage = (ev) => {
        if (ws !== activeWs) return;
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === "state") updateUI(msg);
        } catch {}
      };
      ws.onclose = (ev) => {
        if (ws !== activeWs) return;
        connDot.className = "dot offline";
        monitorOffBtn.disabled = true;
        monitorOnBtn.disabled = true;
        if (ev.code === 4001) {
          connText.textContent = "연결 해제된 PC (인증 만료)";
          return;
        }
        connText.textContent = "릴레이 재연결 중...";
        reconnectTimer = setTimeout(() => {
          if (getSelectedDevice()?.deviceId === dev.deviceId) connectSelected();
        }, 2500);
      };
    }

    function sendCommand(action) {
      if (activeWs && activeWs.readyState === WebSocket.OPEN) {
        activeWs.send(JSON.stringify({ type: "command", action }));
      }
    }

    pairBtn.addEventListener("click", () => claimPairing({ code: codeInput.value.trim() }));
    codeInput.addEventListener("input", () => {
      const digits = codeInput.value.replace(/[^0-9]/g, "").slice(0, 6);
      codeInput.value = digits.length <= 3 ? digits : digits.slice(0, 3) + "-" + digits.slice(3);
    });
    headerAddBtn.addEventListener("click", () => {
      pairErr.textContent = "";
      showPairModal(true);
      codeInput.focus();
    });
    pairCancelBtn.addEventListener("click", () => showPairModal(false));

    monitorOffBtn.addEventListener("click", () => sendCommand("on"));
    monitorOnBtn.addEventListener("click", () => sendCommand("off"));

    renameRoomBtn.addEventListener("click", async () => {
      if (!roomAuth || !roomData) return;
      const next = prompt("새 방 이름을 입력하세요", roomData.name || "내 작업실");
      if (!next || !next.trim()) return;
      try {
        const res = await apiJson("/api/rooms/" + encodeURIComponent(roomAuth.roomId), {
          method: "PATCH",
          token: roomAuth.roomToken,
          body: JSON.stringify({ name: next.trim() }),
        });
        roomData.name = res.name;
        renderRoom();
      } catch (e) { alert(e.message); }
    });

    shareRoomBtn.addEventListener("click", async () => {
      if (!roomAuth) return;
      const shareUrl = location.origin + "/room/" + encodeURIComponent(roomAuth.roomId) + "#" + encodeURIComponent(roomAuth.roomToken);
      try {
        await navigator.clipboard.writeText(shareUrl);
        shareRoomBtn.textContent = "복사됨!";
        setTimeout(() => { shareRoomBtn.textContent = "방 공유 링크"; }, 1800);
      } catch {
        prompt("이 링크를 다른 기기에서 열면 같은 Room에 접속됩니다 (토큰 포함, 타인 공유 주의):", shareUrl);
      }
    });

    leaveRoomBtn.addEventListener("click", () => {
      if (!confirm("이 브라우저에서 현재 Room을 나가시겠습니까? (방 공유 링크가 없으면 다시 접속할 수 없습니다.)")) return;
      disconnectWS();
      saveRoomAuth(null);
      roomData = null;
      selectedDeviceId = null;
      history.replaceState({}, "", "/");
      renderRoom();
    });

    renamePcBtn.addEventListener("click", async () => {
      const dev = getSelectedDevice();
      if (!roomAuth || !dev) return;
      const next = prompt("PC 이름을 입력하세요", dev.name || "");
      if (!next || !next.trim()) return;
      try {
        const res = await apiJson("/api/rooms/" + encodeURIComponent(roomAuth.roomId) + "/devices/" + encodeURIComponent(dev.deviceId), {
          method: "PATCH",
          token: roomAuth.roomToken,
          body: JSON.stringify({ name: next.trim() }),
        });
        roomData.devices = res.devices || [];
        renderRoom();
      } catch (e) { alert(e.message); }
    });

    unpairPcBtn.addEventListener("click", async () => {
      const dev = getSelectedDevice();
      if (!roomAuth || !dev) return;
      if (!confirm((dev.name || "이 PC") + " 연결을 해제하고 토큰을 폐기할까요?")) return;
      try {
        disconnectWS();
        const res = await apiJson("/api/rooms/" + encodeURIComponent(roomAuth.roomId) + "/devices/" + encodeURIComponent(dev.deviceId), {
          method: "DELETE",
          token: roomAuth.roomToken,
        });
        roomData.devices = res.devices || [];
        selectedDeviceId = roomData.devices[0]?.deviceId || null;
        renderRoom();
        connectSelected();
      } catch (e) { alert(e.message); }
    });

    (async function boot() {
      // 1. Check invite URL: /room/<roomId>#<roomToken>
      const roomMatch = location.pathname.match(/^\/room\/([A-Za-z0-9_-]+)$/);
      if (roomMatch && location.hash.length > 1) {
        const inviteToken = decodeURIComponent(location.hash.slice(1));
        saveRoomAuth({ roomId: roomMatch[1], roomToken: inviteToken });
        history.replaceState({}, "", "/room/" + encodeURIComponent(roomMatch[1]));
      }

      roomAuth = loadRoomAuth();
      if (roomAuth) {
        try {
          roomData = await apiJson("/api/rooms/" + encodeURIComponent(roomAuth.roomId), { token: roomAuth.roomToken });
        } catch (e) {
          if (e.status === 401 || e.status === 404) {
            saveRoomAuth(null);
            roomData = null;
          }
        }
      } else {
        await migrateLegacyIfNeeded();
      }

      // 2. Check zero-mixup QR token: /pair#<pair_token>
      if (location.pathname === "/pair" && location.hash.length > 1) {
        const pairToken = decodeURIComponent(location.hash.slice(1));
        history.replaceState({}, "", "/");
        if (roomData) renderRoom();
        await claimPairing({ token: pairToken });
        return;
      }

      renderRoom();
      if (getSelectedDevice()) connectSelected();
    })();
  </script>
</body>
</html>`;

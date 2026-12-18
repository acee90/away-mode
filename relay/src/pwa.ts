export const PWA_MANIFEST = JSON.stringify({
  name: "Away Mode Remote",
  short_name: "Away Mode",
  start_url: "/",
  display: "standalone",
  background_color: "#0b1120",
  theme_color: "#0b1120",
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
  <meta name="theme-color" content="#0b1120" />
  <link rel="manifest" href="/manifest.json" />
  <link rel="icon" href="/icon.svg" type="image/svg+xml" />
  <title>Away Mode Remote</title>
  <style>
    :root {
      --bg: #0b1120;
      --card: #151f32;
      --card2: #0f172a;
      --border: rgba(148, 163, 184, 0.16);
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
    .shell { width: 100%; max-width: 440px; display: flex; flex-direction: column; gap: 12px; }
    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 20px;
      padding: 18px;
      box-shadow: 0 18px 44px rgba(0, 0, 0, .35);
    }
    .topbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
    .brand { display: flex; align-items: center; gap: 10px; }
    .brand h1 { margin: 0; font-size: 19px; font-weight: 800; letter-spacing: -0.3px; }
    .sub { color: var(--muted); font-size: 13px; line-height: 1.45; }
    .dot { width: 9px; height: 9px; border-radius: 50%; background: var(--muted); flex-shrink: 0; }
    .dot.online { background: var(--ok); box-shadow: 0 0 8px rgba(34, 197, 94, .7); }
    .dot.offline { background: var(--danger); }
    .dot.retrying { background: var(--warn); }
    .pc-select {
      background: transparent;
      color: var(--text);
      border: 0;
      font-size: 15px;
      font-weight: 700;
      padding: 4px 2px;
      cursor: pointer;
      max-width: 230px;
    }
    .pc-select option { background: var(--card2); color: var(--text); }
    .mon-box {
      width: 104px;
      height: 64px;
      margin: 6px auto 10px;
      border-radius: 14px;
      background: var(--card2);
      border: 2px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: center;
      position: relative;
      font-size: 13px;
      font-weight: 800;
      letter-spacing: 0.8px;
    }
    .mon-led {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      position: absolute;
      bottom: 6px;
      background: var(--muted);
    }
    .hero { text-align: center; padding: 6px 0 16px; }
    .hero-title { font-size: 24px; font-weight: 800; letter-spacing: -0.3px; }
    .hero-sub { font-size: 13px; color: var(--muted); margin-top: 4px; }
    .switch-card {
      width: 100%;
      background: var(--card2);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 14px 16px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      color: var(--text);
      cursor: pointer;
      transition: border-color .15s, opacity .15s;
    }
    .switch-card:disabled { opacity: .45; cursor: not-allowed; }
    .switch-track {
      width: 78px;
      height: 40px;
      border-radius: 999px;
      padding: 4px;
      background: rgba(148, 163, 184, 0.22);
      border: 1px solid var(--border);
      display: flex;
      align-items: center;
      flex-shrink: 0;
      transition: background .18s;
    }
    .switch-track.on { background: var(--accent); justify-content: flex-end; }
    .switch-track.off { justify-content: flex-start; }
    .switch-knob {
      width: 30px;
      height: 30px;
      border-radius: 50%;
      background: var(--text);
      color: var(--bg);
      font-size: 11px;
      font-weight: 800;
      display: flex;
      align-items: center;
      justify-content: center;
    }
    .stat-strip {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 8px;
      margin-top: 14px;
      padding-top: 14px;
      border-top: 1px solid var(--border);
    }
    .stat-box {
      background: var(--card2);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 10px 8px;
      text-align: center;
    }
    .stat-lbl { font-size: 12px; color: var(--muted); }
    .stat-val { font-size: 14px; font-weight: 700; margin-top: 4px; font-variant-numeric: tabular-nums; }
    .drill-btn {
      width: 100%;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 18px;
      padding: 14px 16px;
      color: var(--text);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      cursor: pointer;
      text-align: left;
    }
    .drill-btn:hover { border-color: rgba(56, 189, 248, .55); }
    .btn {
      width: 100%;
      border: 0;
      border-radius: 12px;
      padding: 12px 14px;
      font-size: 14px;
      font-weight: 700;
      cursor: pointer;
    }
    .btn:disabled { opacity: .45; cursor: not-allowed; }
    .btn-primary { background: var(--accent); color: var(--bg); }
    .btn-sm {
      padding: 7px 11px;
      font-size: 12px;
      font-weight: 600;
      border-radius: 10px;
      background: rgba(255, 255, 255, .07);
      color: var(--text);
      border: 1px solid var(--border);
      cursor: pointer;
    }
    .btn-danger { color: #fca5a5; border-color: rgba(239, 68, 68, .35); }
    .btn-link { background: transparent; border: 0; color: var(--accent); font-size: 13px; font-weight: 700; cursor: pointer; padding: 4px 0; }
    .seg {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 6px;
      background: var(--card2);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 4px;
      margin: 10px 0 12px;
    }
    .seg button {
      border: 0;
      border-radius: 9px;
      padding: 8px 4px;
      font-size: 12px;
      font-weight: 700;
      background: transparent;
      color: var(--muted);
      cursor: pointer;
    }
    .seg button.active { background: var(--accent); color: var(--bg); }
    .metrics { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
    .metric {
      background: var(--card2);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 10px 8px;
      text-align: center;
    }
    .metric-lbl { font-size: 12px; color: var(--muted); }
    .metric-val { font-size: 14px; font-weight: 700; margin-top: 4px; font-variant-numeric: tabular-nums; }
    .pill {
      font-size: 12px;
      font-weight: 700;
      padding: 4px 10px;
      border-radius: 999px;
      background: rgba(56, 189, 248, .16);
      color: var(--accent);
    }
    .comp-bar-bg {
      width: 100%;
      height: 10px;
      border-radius: 999px;
      background: var(--card2);
      overflow: hidden;
      display: flex;
      margin-top: 5px;
    }
    .bars { display: grid; grid-template-columns: repeat(7, 1fr); gap: 6px; align-items: end; height: 68px; margin-top: 12px; }
    .bar-col { display: flex; flex-direction: column; align-items: center; gap: 4px; height: 100%; justify-content: flex-end; }
    .bar-fill { width: 100%; max-width: 24px; border-radius: 6px 6px 2px 2px; background: var(--accent); min-height: 3px; }
    .bar-lbl { font-size: 12px; color: var(--muted); }
    input[type="text"] {
      width: 100%;
      padding: 13px;
      border-radius: 12px;
      border: 1px solid var(--border);
      background: var(--card2);
      color: var(--text);
      font-size: 18px;
      text-align: center;
      letter-spacing: 3px;
      margin: 10px 0;
    }
    input.url-input {
      font-size: 13px;
      text-align: left;
      letter-spacing: 0;
      padding: 10px 12px;
      margin: 0;
    }
    .err { color: #fca5a5; font-size: 13px; min-height: 18px; margin-bottom: 8px; text-align: center; }
    .fan-list { display: flex; flex-direction: column; gap: 10px; margin-top: 10px; }
    .fan-row {
      background: var(--card2);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 12px;
    }
    .fan-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
    .fan-mode {
      font-size: 11px;
      font-weight: 700;
      padding: 3px 8px;
      border-radius: 999px;
      background: rgba(148, 163, 184, .16);
      color: var(--muted);
    }
    .fan-mode.manual { background: rgba(56, 189, 248, .18); color: var(--accent); }
    .fan-ctrl { display: flex; align-items: center; gap: 10px; margin-top: 10px; }
    .fan-slider { flex: 1; accent-color: var(--accent); cursor: pointer; }
    .fan-slider:disabled { opacity: .45; cursor: not-allowed; }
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
  </style>
</head>
<body>
  <div class="shell">
    <!-- PAIRING / JOIN ROOM VIEW -->
    <div id="pairCard" class="card hidden">
      <div class="brand" style="margin-bottom:12px;">
        <img src="/icon.svg" width="30" height="30" alt="" />
        <div>
          <h1>Away Mode</h1>
          <div class="sub">원격 모니터 · 절전 제어 (Room 격리)</div>
        </div>
      </div>

      <div class="sub">
        PC에서 <code>away-mode pair</code> 실행 후 QR을 스캔하거나 6자리 코드를 입력하세요.
      </div>
      <input id="codeInput" type="text" inputmode="numeric" placeholder="482-910" maxlength="7" autocomplete="off" />
      <div id="pairErr" class="err"></div>
      <button id="pairBtn" class="btn btn-primary">PC 연결하기</button>

      <div style="margin-top:14px;padding-top:14px;border-top:1px solid var(--border);">
        <button id="pairJoinToggleBtn" class="btn-sm" style="width:100%;">다른 기기의 Room 공유 링크로 입장</button>
        <div id="pairJoinBox" class="hidden" style="margin-top:10px;display:flex;gap:8px;">
          <input id="pairJoinInput" class="url-input" type="text" placeholder="https://.../room/...#..." />
          <button id="pairJoinApplyBtn" class="btn-sm" style="white-space:nowrap;">입장</button>
        </div>
      </div>

      <button id="pairCancelBtn" class="btn-sm hidden" style="margin-top:10px;width:100%;">홈으로 돌아가기</button>
    </div>

    <!-- LEVEL 1: HOME VIEW -->
    <div id="homeView" class="hidden" style="display:flex;flex-direction:column;gap:12px;">
      <div class="card" style="padding:14px 16px;">
        <div class="topbar">
          <div style="display:flex;align-items:center;gap:8px;min-width:0;">
            <span id="homeOnlineDot" class="dot"></span>
            <select id="pcSelect" class="pc-select"></select>
          </div>
          <button id="goAdvTopBtn" class="btn-sm">세부 설정 ›</button>
        </div>
      </div>

      <div class="card">
        <div class="hero">
          <div class="mon-box">
            <span id="homeMonText">--</span>
            <span id="homeMonLed" class="mon-led"></span>
          </div>
          <div id="homeHeroTitle" class="hero-title">--</div>
          <div id="homeHeroSub" class="hero-sub">상태를 불러오는 중...</div>
        </div>

        <button id="homeSwitchBtn" class="switch-card" disabled>
          <div style="text-align:left;">
            <div style="font-size:15px;font-weight:700;">REMOTE 모드</div>
            <div id="homeSwitchHint" class="sub" style="font-size:12px;">모니터 전원 &amp; 절전 제어</div>
          </div>
          <div id="homeSwitchTrack" class="switch-track off">
            <span id="homeSwitchKnob" class="switch-knob">OFF</span>
          </div>
        </button>

        <div class="stat-strip">
          <div class="stat-box">
            <div class="stat-lbl">유지시간</div>
            <div id="homeDuration" class="stat-val">--</div>
          </div>
          <div class="stat-box">
            <div class="stat-lbl">절약 예상</div>
            <div id="homeSavings" class="stat-val" style="color:var(--ok);">--</div>
          </div>
          <div class="stat-box">
            <div class="stat-lbl">모니터</div>
            <div id="homeMonState" class="stat-val">--</div>
          </div>
        </div>
      </div>

      <button id="goAdvBottomBtn" class="drill-btn">
        <div>
          <div style="font-size:13px;font-weight:700;">전력·온도 상세 및 Room 설정</div>
          <div id="homeAdvPreview" class="sub" style="font-size:12px;">실측 전력, 프로필, 다중 PC 관리</div>
        </div>
        <span style="color:var(--accent);font-weight:700;font-size:13px;">열기 ›</span>
      </button>
    </div>

    <!-- LEVEL 2: ADVANCED VIEW -->
    <div id="advView" class="hidden" style="display:flex;flex-direction:column;gap:12px;">
      <div class="card" style="padding:13px 16px;">
        <div class="topbar">
          <button id="backHomeBtn" class="btn-link">‹ 홈으로</button>
          <span style="font-size:15px;font-weight:700;">세부 설정 &amp; 전력 상세</span>
          <button id="refreshBtn" class="btn-sm">새로고침</button>
        </div>
      </div>

      <!-- Power Profile & Live Sensors -->
      <div id="advPowerCard" class="card">
        <div class="topbar">
          <span style="font-size:14px;font-weight:700;">원격 전력 프로필 &amp; 실시간 센서</span>
          <span id="advProfilePill" class="pill">--</span>
        </div>
        <div id="profileSeg" class="seg">
          <button data-prof="adaptive">자동</button>
          <button data-prof="power-saver">절전</button>
          <button data-prof="balanced">균형</button>
          <button data-prof="performance">고성능</button>
        </div>
        <div id="advPowerMetrics" class="metrics"></div>
        <div id="advRaplNote" class="sub hidden" style="margin-top:10px;font-size:12px;">
          CPU 전력(RAPL)은 읽기 권한이 없어 GPU 실측치만 표시 중입니다.
        </div>
      </div>

      <!-- PC Fan Speed & PWM Control -->
      <div id="advFanCard" class="card hidden">
        <div class="topbar">
          <span style="font-size:14px;font-weight:700;">PC 팬 속도 &amp; 제어</span>
          <button id="fanAllAutoBtn" class="btn-sm hidden">전체 자동</button>
        </div>
        <div id="advFanList" class="fan-list"></div>
        <div id="advFanFailsafeNote" class="sub hidden" style="margin-top:10px;font-size:12px;color:var(--warn);"></div>
        <div id="advFanPermNote" class="sub hidden" style="margin-top:10px;font-size:12px;">
          일부 팬은 Linux hwmon 쓰기 권한(99-away-mode-hwmon.rules)이 필요합니다.
        </div>
      </div>

      <!-- ON vs OFF Savings Comparison + Day/Week/Month History -->
      <div id="advUsageCard" class="card hidden">
        <div class="topbar" style="margin-bottom:10px;">
          <span style="font-size:14px;font-weight:700;">REMOTE ON 절감 비교</span>
          <span id="advDeltaPill" class="pill" style="color:var(--ok);background:rgba(34,197,94,.16);">모니터 약 -30W</span>
        </div>
        <div id="periodSeg" class="seg" style="grid-template-columns:repeat(3,1fr);">
          <button data-period="today" class="active">오늘</button>
          <button data-period="week">7일</button>
          <button data-period="month">30일</button>
        </div>
        <div id="advCompareBox" class="hidden" style="margin-bottom:12px;font-size:12px;">
          <div style="margin-bottom:8px;">
            <div class="topbar"><span class="sub">모니터 ON 평균</span><span id="advOnAvgText" style="font-weight:700;">--</span></div>
            <div class="comp-bar-bg">
              <div id="advOnPcBar" style="background:var(--accent);height:100%;"></div>
              <div id="advOnMonBar" style="background:var(--warn);height:100%;"></div>
            </div>
          </div>
          <div>
            <div class="topbar"><span class="sub">REMOTE ON 평균</span><span id="advOffAvgText" style="font-weight:700;color:var(--ok);">--</span></div>
            <div class="comp-bar-bg">
              <div id="advOffBar" style="background:var(--ok);height:100%;"></div>
            </div>
          </div>
        </div>
        <div id="advUsageMetrics" class="metrics"></div>
        <div id="advUsageBars" class="bars"></div>
      </div>

      <!-- Room & PC Management -->
      <div class="card" style="display:flex;flex-direction:column;gap:10px;">
        <div class="topbar">
          <div style="font-size:14px;font-weight:700;">Room: <span id="advRoomName">내 작업실</span></div>
          <div style="display:flex;gap:6px;">
            <button id="renameRoomBtn" class="btn-sm">방 이름</button>
            <button id="addPcBtn" class="btn-sm" style="background:var(--accent);color:var(--bg);border-color:transparent;">+ PC 추가</button>
          </div>
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <button id="shareRoomBtn" class="btn-sm">방 공유 링크 복사</button>
          <button id="advJoinToggleBtn" class="btn-sm">방 링크로 입장</button>
        </div>
        <div id="advJoinBox" class="hidden" style="display:flex;gap:8px;">
          <input id="advJoinInput" class="url-input" type="text" placeholder="https://.../room/...#..." />
          <button id="advJoinApplyBtn" class="btn-sm" style="white-space:nowrap;">입장</button>
        </div>
        <div style="display:flex;justify-content:space-between;gap:8px;padding-top:8px;border-top:1px solid var(--border);flex-wrap:wrap;">
          <button id="renamePcBtn" class="btn-sm">PC 이름 변경</button>
          <button id="unpairPcBtn" class="btn-sm btn-danger">이 PC 연결 해제</button>
          <button id="leaveRoomBtn" class="btn-sm btn-danger">방 나가기</button>
        </div>
      </div>
    </div>

    <div class="notice">
      위치 기반 자동 OFF/ON(지오펜스)은 iOS 앱 전용 기능입니다.
    </div>
  </div>

  <script>
    const ROOM_KEY = "away_mode_room_v2";
    const LEGACY_KEY = "away_mode_pairing_v1";

    const pairCard = document.getElementById("pairCard");
    const homeView = document.getElementById("homeView");
    const advView = document.getElementById("advView");
    const codeInput = document.getElementById("codeInput");
    const pairErr = document.getElementById("pairErr");
    const pairBtn = document.getElementById("pairBtn");
    const pairCancelBtn = document.getElementById("pairCancelBtn");
    const pairJoinToggleBtn = document.getElementById("pairJoinToggleBtn");
    const pairJoinBox = document.getElementById("pairJoinBox");
    const pairJoinInput = document.getElementById("pairJoinInput");
    const pairJoinApplyBtn = document.getElementById("pairJoinApplyBtn");

    const homeOnlineDot = document.getElementById("homeOnlineDot");
    const pcSelect = document.getElementById("pcSelect");
    const homeMonText = document.getElementById("homeMonText");
    const homeMonLed = document.getElementById("homeMonLed");
    const homeHeroTitle = document.getElementById("homeHeroTitle");
    const homeHeroSub = document.getElementById("homeHeroSub");
    const homeSwitchBtn = document.getElementById("homeSwitchBtn");
    const homeSwitchHint = document.getElementById("homeSwitchHint");
    const homeSwitchTrack = document.getElementById("homeSwitchTrack");
    const homeSwitchKnob = document.getElementById("homeSwitchKnob");
    const homeDuration = document.getElementById("homeDuration");
    const homeSavings = document.getElementById("homeSavings");
    const homeMonState = document.getElementById("homeMonState");
    const homeAdvPreview = document.getElementById("homeAdvPreview");

    const advProfilePill = document.getElementById("advProfilePill");
    const profileSegBtns = document.querySelectorAll("#profileSeg button");
    const periodSegBtns = document.querySelectorAll("#periodSeg button");
    const advPowerMetrics = document.getElementById("advPowerMetrics");
    const advRaplNote = document.getElementById("advRaplNote");
    const advFanCard = document.getElementById("advFanCard");
    const fanAllAutoBtn = document.getElementById("fanAllAutoBtn");
    const advFanList = document.getElementById("advFanList");
    const advFanFailsafeNote = document.getElementById("advFanFailsafeNote");
    const advFanPermNote = document.getElementById("advFanPermNote");
    const advUsageCard = document.getElementById("advUsageCard");
    const advDeltaPill = document.getElementById("advDeltaPill");
    const advCompareBox = document.getElementById("advCompareBox");
    const advOnAvgText = document.getElementById("advOnAvgText");
    const advOffAvgText = document.getElementById("advOffAvgText");
    const advOnPcBar = document.getElementById("advOnPcBar");
    const advOnMonBar = document.getElementById("advOnMonBar");
    const advOffBar = document.getElementById("advOffBar");
    const advUsageMetrics = document.getElementById("advUsageMetrics");
    const advUsageBars = document.getElementById("advUsageBars");
    const advRoomName = document.getElementById("advRoomName");
    const advJoinBox = document.getElementById("advJoinBox");
    const advJoinInput = document.getElementById("advJoinInput");

    let roomAuth = null;
    let roomData = null;
    let selectedDeviceId = null;
    let activeWs = null;
    let reconnectTimer = null;
    let tickTimer = null;
    let currentState = null;
    let screen = "home"; // "home" | "adv" | "pair"
    let usagePeriod = "today"; // "today" | "week" | "month"
    let draggingFanId = null;

    const FAN_MODE_LABELS = {
      auto: "자동",
      manual: "수동",
      full: "최대",
      readonly: "읽기 전용",
    };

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
      adaptive: "자동",
      none: "기본",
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

    function setScreen(next) {
      screen = next;
      const hasDevices = Boolean(roomData && roomData.devices && roomData.devices.length > 0);
      if (!hasDevices && next !== "pair") screen = "pair";
      pairCard.classList.toggle("hidden", screen !== "pair");
      homeView.classList.toggle("hidden", screen !== "home");
      advView.classList.toggle("hidden", screen !== "adv");
      pairCancelBtn.classList.toggle("hidden", !hasDevices);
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
      renderRoomList();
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

    async function joinRoomByLink(rawUrl) {
      let parsed;
      try { parsed = new URL(rawUrl.trim()); } catch { throw new Error("올바른 Room URL을 입력하세요."); }
      const m = parsed.pathname.match(/^\/room\/([A-Za-z0-9_-]+)$/);
      const tok = parsed.hash.length > 1 ? decodeURIComponent(parsed.hash.slice(1)) : "";
      if (!m || !tok) throw new Error("Room 링크 형식(/room/<id>#<token>)이 아닙니다.");
      const data = await apiJson("/api/rooms/" + encodeURIComponent(m[1]), { token: tok });
      saveRoomAuth({ roomId: m[1], roomToken: tok });
      roomData = data;
      selectedDeviceId = data.devices?.[0]?.deviceId || null;
      history.replaceState({}, "", "/room/" + encodeURIComponent(m[1]));
      renderRoomList();
      setScreen("home");
      connectSelected();
    }

    async function claimPairing(payload) {
      pairErr.textContent = "";
      pairBtn.disabled = true;
      try {
        const claim = await apiJson("/api/pair/claim", { method: "POST", body: JSON.stringify(payload) });
        await addDeviceToRoom(claim);
        codeInput.value = "";
        setScreen("home");
        connectSelected();
      } catch (e) {
        pairErr.textContent = e.message;
        setScreen("pair");
      } finally {
        pairBtn.disabled = false;
      }
    }

    function getSelectedDevice() {
      if (!roomData || !roomData.devices) return null;
      return roomData.devices.find((d) => d.deviceId === selectedDeviceId) || roomData.devices[0] || null;
    }

    function renderRoomList() {
      if (!roomData || !roomData.devices || roomData.devices.length === 0) {
        setScreen("pair");
        return;
      }
      advRoomName.textContent = roomData.name || "내 작업실";
      if (!roomData.devices.some((d) => d.deviceId === selectedDeviceId)) {
        selectedDeviceId = roomData.devices[0].deviceId;
      }
      pcSelect.replaceChildren();
      for (const dev of roomData.devices) {
        const opt = document.createElement("option");
        opt.value = dev.deviceId;
        opt.textContent = dev.name || ("PC · " + dev.deviceId.slice(-4));
        if (dev.deviceId === selectedDeviceId) opt.selected = true;
        pcSelect.appendChild(opt);
      }
      setScreen(screen === "pair" ? "home" : screen);
    }

    function makeMetric(label, value) {
      const box = document.createElement("div");
      box.className = "metric";
      const lbl = document.createElement("div");
      lbl.className = "metric-lbl";
      lbl.textContent = label;
      const val = document.createElement("div");
      val.className = "metric-val";
      val.textContent = value;
      box.append(lbl, val);
      return box;
    }

    function formatClock(sec) {
      const s = Math.max(0, Math.floor(sec));
      const h = String(Math.floor(s / 3600)).padStart(2, "0");
      const m = String(Math.floor((s % 3600) / 60)).padStart(2, "0");
      const r = String(s % 60).padStart(2, "0");
      return h + ":" + m + ":" + r;
    }

    function formatDuration(sec) {
      const s = Math.max(0, Math.floor(sec));
      const h = Math.floor(s / 3600);
      const m = Math.floor((s % 3600) / 60);
      if (h > 0) return h + "시간 " + m + "분";
      if (m > 0) return m + "분";
      return s + "초";
    }

    function computeTodaySeconds(usage, online) {
      if (!usage || !Array.isArray(usage.periods)) return 0;
      const now = Date.now();
      const dayStart = new Date();
      dayStart.setHours(0, 0, 0, 0);
      const periods = usage.periods.slice();
      if (online && usage.activeSince) periods.push([usage.activeSince, now]);
      let total = 0;
      for (const p of periods) {
        const a = Math.max(dayStart.getTime(), p[0]);
        const b = Math.min(now, p[1]);
        if (b > a) total += (b - a) / 1000;
      }
      return total;
    }

    function renderHomeStats(state) {
      if (!state) return;
      const online = Boolean(state.deviceOnline);
      const isRemote = state.mode === "REMOTE";
      const todaySec = computeTodaySeconds(state.usage, online);

      if (isRemote && online && state.lastChangedAt) {
        const started = Date.parse(state.lastChangedAt);
        const sec = Number.isFinite(started) ? Math.max(0, (Date.now() - started) / 1000) : 0;
        homeDuration.textContent = formatClock(sec);
      } else {
        homeDuration.textContent = todaySec > 0 ? ("오늘 " + formatDuration(todaySec)) : "0분";
      }

      const stats = state.power && state.power.stats;
      const todayHist = stats && stats.history && stats.history.today;
      if (todayHist && typeof todayHist.saved_wh === "number" && todayHist.saved_wh > 0) {
        homeSavings.textContent = Math.round(todayHist.saved_wh) + " Wh";
      } else if (stats && typeof stats.saved_wh === "number" && stats.saved_wh > 0) {
        homeSavings.textContent = Math.round(stats.saved_wh) + " Wh";
      } else {
        const wh = (todaySec / 3600) * 30;
        homeSavings.textContent = wh < 1 && todaySec > 0 ? "< 1 Wh" : (Math.round(wh) + " Wh");
      }
    }

    function renderPower(power) {
      if (!power || typeof power !== "object") {
        advPowerMetrics.replaceChildren(makeMetric("센서", "대기 중"));
        advProfilePill.textContent = "--";
        homeAdvPreview.textContent = "전력·온도, 프로필, 다중 PC 관리";
        return;
      }
      const pMode = power.profile_mode || "adaptive";
      const profText = PROFILE_LABELS[power.profile] || power.profile || "--";
      advProfilePill.textContent = pMode === "adaptive" ? (profText + " · 자동") : profText;

      profileSegBtns.forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.prof === pMode);
      });

      const items = [];
      if (typeof power.total_power_w === "number") items.push(makeMetric("본체 실측", power.total_power_w.toFixed(1) + " W"));
      if (typeof power.cpu_power_w === "number") items.push(makeMetric("CPU (RAPL)", power.cpu_power_w.toFixed(1) + " W"));
      else items.push(makeMetric("CPU (RAPL)", power.cpu_rapl_available ? "측정 중" : "권한 필요"));
      if (typeof power.gpu_power_w === "number") items.push(makeMetric("GPU (PPT)", power.gpu_power_w.toFixed(1) + " W"));
      if (typeof power.cpu_percent === "number") items.push(makeMetric("CPU", power.cpu_percent.toFixed(1) + "%"));
      if (typeof power.mem_used_percent === "number") items.push(makeMetric("RAM", power.mem_used_percent.toFixed(1) + "%"));
      if (typeof power.cpu_temp_c === "number") items.push(makeMetric("CPU 온도", power.cpu_temp_c.toFixed(1) + "°C"));
      if (typeof power.gpu_temp_c === "number") items.push(makeMetric("GPU 온도", power.gpu_temp_c.toFixed(1) + "°C"));
      advPowerMetrics.replaceChildren(...items);
      advRaplNote.classList.toggle("hidden", Boolean(power.cpu_rapl_available));

      const previewParts = [];
      if (typeof power.total_power_w === "number") previewParts.push("본체 " + power.total_power_w.toFixed(1) + "W");
      if (typeof power.cpu_temp_c === "number") previewParts.push("CPU " + power.cpu_temp_c.toFixed(1) + "°C");
      if (Array.isArray(power.fans)) {
        const activeFan = power.fans.find((f) => typeof f.rpm === "number" && f.rpm > 0);
        if (activeFan) previewParts.push("팬 " + activeFan.rpm + " RPM");
      }
      previewParts.push(advProfilePill.textContent);
      homeAdvPreview.textContent = previewParts.join(" · ");
    }

    function renderFans(power, online) {
      const fans = power && Array.isArray(power.fans) ? power.fans : [];
      if (fans.length === 0) {
        advFanCard.classList.add("hidden");
        return;
      }
      advFanCard.classList.remove("hidden");
      const anyManual = fans.some((f) => f.writable && f.mode === "manual");
      fanAllAutoBtn.classList.toggle("hidden", !anyManual);
      fanAllAutoBtn.disabled = !online;

      if (power && power.fan_failsafe_triggered) {
        advFanFailsafeNote.textContent = "고온 보호(" + (power.fan_failsafe_temp_c || 85) + "°C)로 수동 팬 제어가 자동 모드로 복원되었습니다.";
        advFanFailsafeNote.classList.remove("hidden");
      } else {
        advFanFailsafeNote.classList.add("hidden");
      }
      advFanPermNote.classList.toggle("hidden", !fans.some((f) => f.controllable && !f.writable));

      if (draggingFanId) return;
      advFanList.replaceChildren();
      for (const fan of fans) {
        const row = document.createElement("div");
        row.className = "fan-row";

        const head = document.createElement("div");
        head.className = "fan-head";
        const left = document.createElement("div");
        const title = document.createElement("div");
        title.style.fontSize = "13px";
        title.style.fontWeight = "700";
        title.textContent = fan.name || fan.id;
        const sub = document.createElement("div");
        sub.className = "sub";
        sub.style.fontSize = "12px";
        const rpmText = typeof fan.rpm === "number" ? (fan.rpm > 0 ? fan.rpm + " RPM" : "정지 (0 RPM)") : "--";
        sub.textContent = typeof fan.percent === "number" ? (rpmText + " · " + fan.percent + "%") : rpmText;
        left.append(title, sub);

        const badge = document.createElement("span");
        badge.className = "fan-mode" + (fan.mode === "manual" ? " manual" : "");
        badge.textContent = FAN_MODE_LABELS[fan.mode] || fan.mode;
        head.append(left, badge);
        row.appendChild(head);

        if (fan.controllable && fan.writable) {
          const ctrl = document.createElement("div");
          ctrl.className = "fan-ctrl";

          const autoBtn = document.createElement("button");
          autoBtn.className = "btn-sm";
          if (fan.mode === "auto") {
            autoBtn.style.background = "var(--accent)";
            autoBtn.style.color = "var(--bg)";
            autoBtn.style.borderColor = "transparent";
          }
          autoBtn.textContent = "자동";
          autoBtn.disabled = !online;
          autoBtn.addEventListener("click", () => sendCommand("set_fan", { fan_id: fan.id, mode: "auto" }));

          const slider = document.createElement("input");
          slider.type = "range";
          slider.min = "0";
          slider.max = "100";
          slider.step = "5";
          slider.className = "fan-slider";
          slider.disabled = !online;
          slider.value = String(typeof fan.percent === "number" ? fan.percent : 0);

          const pctLbl = document.createElement("span");
          pctLbl.style.fontSize = "12px";
          pctLbl.style.fontWeight = "700";
          pctLbl.style.minWidth = "38px";
          pctLbl.style.textAlign = "right";
          pctLbl.textContent = slider.value + "%";

          slider.addEventListener("pointerdown", () => { draggingFanId = fan.id; });
          slider.addEventListener("touchstart", () => { draggingFanId = fan.id; }, { passive: true });
          slider.addEventListener("input", () => { pctLbl.textContent = slider.value + "%"; });
          slider.addEventListener("change", () => {
            draggingFanId = null;
            sendCommand("set_fan", { fan_id: fan.id, mode: "manual", percent: Number(slider.value) });
          });
          slider.addEventListener("pointerup", () => {
            setTimeout(() => { if (draggingFanId === fan.id) draggingFanId = null; }, 200);
          });

          ctrl.append(autoBtn, slider, pctLbl);
          row.appendChild(ctrl);
        }

        advFanList.appendChild(row);
      }
    }

    function renderUsage(state) {
      const usage = state.usage;
      const stats = state.power && state.power.stats;
      const online = Boolean(state.deviceOnline);
      if (!usage && !stats) {
        advUsageCard.classList.add("hidden");
        return;
      }
      advUsageCard.classList.remove("hidden");

      periodSegBtns.forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.period === usagePeriod);
      });

      const history = stats && stats.history;
      const periodSum = (history && history[usagePeriod]) || stats || {};
      const monW = (stats && stats.monitor_est_w) || 30;

      if (typeof periodSum.normal_avg_w === "number" && typeof periodSum.remote_avg_w === "number") {
        advCompareBox.classList.remove("hidden");
        const onTotal = periodSum.normal_avg_w + monW;
        advOnAvgText.textContent = "본체 " + periodSum.normal_avg_w.toFixed(1) + "W + 모니터 ~" + monW + "W";
        advOffAvgText.textContent = "본체 " + periodSum.remote_avg_w.toFixed(1) + "W + 모니터 0W";
        const pcPct = Math.round((periodSum.normal_avg_w / onTotal) * 100);
        advOnPcBar.style.width = pcPct + "%";
        advOnMonBar.style.width = (100 - pcPct) + "%";
        advOffBar.style.width = Math.min(100, Math.round((periodSum.remote_avg_w / onTotal) * 100)) + "%";
        advDeltaPill.textContent = "총 -" + periodSum.delta_w.toFixed(1) + "W (-" + periodSum.delta_percent + "%)";
      } else {
        advCompareBox.classList.add("hidden");
        advDeltaPill.textContent = "모니터 약 -" + monW + "W";
      }

      const periodLabel = usagePeriod === "today" ? "오늘 OFF" : (usagePeriod === "week" ? "7일 OFF" : "30일 OFF");
      const todaySec = computeTodaySeconds(usage, online);
      const offSec = typeof periodSum.remote_sec === "number" && periodSum.remote_sec > 0 ? periodSum.remote_sec : (usagePeriod === "today" ? todaySec : 0);
      const wh = typeof periodSum.saved_wh === "number" && periodSum.saved_wh > 0 ? periodSum.saved_wh : (offSec / 3600) * 30;
      const won = typeof periodSum.saved_won === "number" && periodSum.saved_won > 0 ? Math.round(periodSum.saved_won) : Math.round((wh / 1000) * 200);
      advUsageMetrics.replaceChildren(
        makeMetric(periodLabel, formatDuration(offSec)),
        makeMetric("절약 전력", wh < 1 && offSec > 0 ? "< 1 Wh" : Math.round(wh) + " Wh"),
        makeMetric("예상 절감", won < 1 && offSec > 0 ? "< 1원" : won + "원"),
      );

      const histDays = periodSum && Array.isArray(periodSum.days) ? periodSum.days : null;
      if (histDays && histDays.length > 0) {
        const displayDays = histDays.length > 14 ? histDays.filter((_, idx) => idx >= histDays.length - 14) : histDays;
        let maxWh = 1;
        for (const item of displayDays) {
          if (item.saved_wh > maxWh) maxWh = item.saved_wh;
        }
        advUsageBars.style.gridTemplateColumns = "repeat(" + displayDays.length + ", 1fr)";
        advUsageBars.replaceChildren();
        for (const item of displayDays) {
          const col = document.createElement("div");
          col.className = "bar-col";
          const fill = document.createElement("div");
          fill.className = "bar-fill";
          fill.style.height = (item.saved_wh > 0 ? Math.max(8, Math.round((item.saved_wh / maxWh) * 100)) : 4) + "%";
          fill.style.opacity = item.saved_wh > 0 ? "1" : "0.2";
          const lbl = document.createElement("div");
          lbl.className = "bar-lbl";
          const parts = String(item.day || "").split("-");
          lbl.textContent = parts.length === 3 ? (Number(parts[1]) + "/" + Number(parts[2])) : item.day;
          col.append(fill, lbl);
          advUsageBars.appendChild(col);
        }
      } else if (usage && Array.isArray(usage.periods)) {
        const dayStart = new Date();
        dayStart.setHours(0, 0, 0, 0);
        const periods = usage.periods.slice();
        if (online && usage.activeSince) periods.push([usage.activeSince, Date.now()]);
        const days = [];
        let maxSec = 1;
        for (let i = 6; i >= 0; i--) {
          const d = new Date(dayStart.getTime() - i * 86400000);
          let s = 0;
          for (const p of periods) {
            const a = Math.max(d.getTime(), p[0]);
            const b = Math.min(d.getTime() + 86400000, p[1]);
            if (b > a) s += (b - a) / 1000;
          }
          if (s > maxSec) maxSec = s;
          days.push({ label: (d.getMonth() + 1) + "/" + d.getDate(), sec: s });
        }
        advUsageBars.style.gridTemplateColumns = "repeat(7, 1fr)";
        advUsageBars.replaceChildren();
        for (const item of days) {
          const col = document.createElement("div");
          col.className = "bar-col";
          const fill = document.createElement("div");
          fill.className = "bar-fill";
          fill.style.height = (item.sec > 0 ? Math.max(8, Math.round((item.sec / maxSec) * 100)) : 4) + "%";
          fill.style.opacity = item.sec > 0 ? "1" : "0.2";
          const lbl = document.createElement("div");
          lbl.className = "bar-lbl";
          lbl.textContent = item.label;
          col.append(fill, lbl);
          advUsageBars.appendChild(col);
        }
      } else {
        advUsageBars.replaceChildren();
      }
    }

    function updateUI(state) {
      currentState = state;
      const online = Boolean(state.deviceOnline);
      homeOnlineDot.className = "dot " + (online ? "online" : "offline");

      const awaitingFirstReport = state.mode === "NORMAL" && state.lastReason === "unknown" && !state.lastChangedAt;
      const mode = awaitingFirstReport ? null : state.mode;
      homeSwitchBtn.disabled = !online || !mode;

      if (mode === "REMOTE") {
        homeMonText.textContent = "OFF";
        homeMonText.style.color = "var(--muted)";
        homeMonLed.style.background = "var(--accent)";
        homeHeroTitle.textContent = "REMOTE ON";
        homeHeroTitle.style.color = "var(--accent)";
        homeHeroSub.textContent = (online ? "모니터 꺼짐" : "오프라인 · 마지막 상태") + " · " + (REASON_LABELS[state.lastReason] || "원격 작업 중");
        homeSwitchHint.textContent = "끄면 모니터가 다시 켜집니다";
        homeSwitchTrack.className = "switch-track on";
        homeSwitchKnob.textContent = "ON";
        homeMonState.textContent = "꺼짐";
        homeMonState.style.color = "var(--accent)";
      } else if (mode === "NORMAL") {
        homeMonText.textContent = "ON";
        homeMonText.style.color = "var(--ok)";
        homeMonLed.style.background = "var(--ok)";
        homeHeroTitle.textContent = "REMOTE OFF";
        homeHeroTitle.style.color = "var(--ok)";
        homeHeroSub.textContent = (online ? "모니터 켜짐" : "오프라인 · 마지막 상태") + " · " + (REASON_LABELS[state.lastReason] || "일반 사용 중");
        homeSwitchHint.textContent = "켜면 모니터가 절전으로 꺼집니다";
        homeSwitchTrack.className = "switch-track off";
        homeSwitchKnob.textContent = "OFF";
        homeMonState.textContent = "켜짐";
        homeMonState.style.color = "var(--ok)";
      } else {
        homeMonText.textContent = "--";
        homeHeroTitle.textContent = online ? "상태 확인 중" : "받은 상태 없음";
        homeHeroTitle.style.color = "var(--muted)";
        homeHeroSub.textContent = "상태 동기화 대기 중";
        homeMonState.textContent = "--";
      }

      renderHomeStats(state);
      renderPower(state.power);
      renderFans(state.power, online);
      renderUsage(state);
    }

    function disconnectWS() {
      if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
      if (tickTimer) { clearInterval(tickTimer); tickTimer = null; }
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

      homeOnlineDot.className = "dot retrying";
      homeHeroTitle.textContent = "연결 중...";
      homeHeroTitle.style.color = "var(--muted)";
      homeHeroSub.textContent = "PC 릴레이와 연결하고 있습니다";
      homeSwitchBtn.disabled = true;

      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      const url = proto + "//" + location.host + "/ws/client?device_id=" + encodeURIComponent(dev.deviceId) + "&token=" + encodeURIComponent(dev.clientToken);
      const ws = new WebSocket(url);
      activeWs = ws;

      tickTimer = setInterval(() => {
        if (currentState) renderHomeStats(currentState);
      }, 1000);

      ws.onmessage = (ev) => {
        if (ws !== activeWs) return;
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === "state") updateUI(msg);
        } catch {}
      };
      ws.onclose = (ev) => {
        if (ws !== activeWs) return;
        homeOnlineDot.className = "dot offline";
        homeSwitchBtn.disabled = true;
        if (ev.code === 4001) {
          homeHeroTitle.textContent = "인증 만료";
          homeHeroSub.textContent = "연결 해제된 PC입니다. 다시 페어링하세요.";
          return;
        }
        homeHeroSub.textContent = "릴레이 재연결 중...";
        reconnectTimer = setTimeout(() => {
          if (getSelectedDevice()?.deviceId === dev.deviceId) connectSelected();
        }, 2500);
      };
    }

    function sendCommand(action, extra = {}) {
      if (activeWs && activeWs.readyState === WebSocket.OPEN) {
        activeWs.send(JSON.stringify({ type: "command", action, ...extra }));
      }
    }

    // Events
    pairBtn.addEventListener("click", () => claimPairing({ code: codeInput.value.trim() }));
    codeInput.addEventListener("input", () => {
      const digits = codeInput.value.replace(/[^0-9]/g, "").slice(0, 6);
      codeInput.value = digits.length <= 3 ? digits : digits.slice(0, 3) + "-" + digits.slice(3);
    });
    pairCancelBtn.addEventListener("click", () => setScreen("home"));
    pairJoinToggleBtn.addEventListener("click", () => pairJoinBox.classList.toggle("hidden"));
    pairJoinApplyBtn.addEventListener("click", async () => {
      pairErr.textContent = "";
      try { await joinRoomByLink(pairJoinInput.value); } catch (e) { pairErr.textContent = e.message; }
    });

    pcSelect.addEventListener("change", () => {
      selectedDeviceId = pcSelect.value;
      connectSelected();
    });

    homeSwitchBtn.addEventListener("click", () => {
      if (!currentState) return;
      sendCommand(currentState.mode === "REMOTE" ? "off" : "on");
    });

    document.getElementById("goAdvTopBtn").addEventListener("click", () => setScreen("adv"));
    document.getElementById("goAdvBottomBtn").addEventListener("click", () => setScreen("adv"));
    document.getElementById("backHomeBtn").addEventListener("click", () => setScreen("home"));
    document.getElementById("refreshBtn").addEventListener("click", () => sendCommand("status"));

    profileSegBtns.forEach((btn) => {
      btn.addEventListener("click", () => {
        sendCommand("set_power_profile", { profile: btn.dataset.prof });
      });
    });

    fanAllAutoBtn.addEventListener("click", () => {
      sendCommand("set_fan", { fan_id: "all", mode: "auto" });
    });

    periodSegBtns.forEach((btn) => {
      btn.addEventListener("click", () => {
        usagePeriod = btn.dataset.period || "today";
        if (currentState) renderUsage(currentState);
      });
    });

    document.getElementById("addPcBtn").addEventListener("click", () => {
      pairErr.textContent = "";
      setScreen("pair");
      codeInput.focus();
    });

    document.getElementById("renameRoomBtn").addEventListener("click", async () => {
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
        renderRoomList();
      } catch (e) { alert(e.message); }
    });

    document.getElementById("shareRoomBtn").addEventListener("click", async (e) => {
      if (!roomAuth) return;
      const btn = e.currentTarget;
      const shareUrl = location.origin + "/room/" + encodeURIComponent(roomAuth.roomId) + "#" + encodeURIComponent(roomAuth.roomToken);
      try {
        await navigator.clipboard.writeText(shareUrl);
        btn.textContent = "복사됨!";
        setTimeout(() => { btn.textContent = "방 공유 링크 복사"; }, 1800);
      } catch {
        prompt("다른 기기에서 열면 같은 Room에 접속됩니다 (타인 공유 주의):", shareUrl);
      }
    });

    document.getElementById("advJoinToggleBtn").addEventListener("click", () => advJoinBox.classList.toggle("hidden"));
    document.getElementById("advJoinApplyBtn").addEventListener("click", async () => {
      try {
        await joinRoomByLink(advJoinInput.value);
        advJoinBox.classList.add("hidden");
        advJoinInput.value = "";
      } catch (e) { alert(e.message); }
    });

    document.getElementById("renamePcBtn").addEventListener("click", async () => {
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
        renderRoomList();
      } catch (e) { alert(e.message); }
    });

    document.getElementById("unpairPcBtn").addEventListener("click", async () => {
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
        renderRoomList();
        connectSelected();
      } catch (e) { alert(e.message); }
    });

    document.getElementById("leaveRoomBtn").addEventListener("click", () => {
      if (!confirm("이 브라우저에서 현재 Room을 나가시겠습니까?")) return;
      disconnectWS();
      saveRoomAuth(null);
      roomData = null;
      selectedDeviceId = null;
      history.replaceState({}, "", "/");
      setScreen("pair");
    });

    (async function boot() {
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

      if (location.pathname === "/pair" && location.hash.length > 1) {
        const pairToken = decodeURIComponent(location.hash.slice(1));
        history.replaceState({}, "", "/");
        if (roomData) renderRoomList();
        await claimPairing({ token: pairToken });
        return;
      }

      renderRoomList();
      if (getSelectedDevice()) connectSelected();
    })();
  </script>
</body>
</html>`;

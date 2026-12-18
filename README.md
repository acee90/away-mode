<div align="center">

# Away Mode

**외출할 땐 모니터만 끄고, 원격 작업은 그대로.**

Ubuntu Desktop과 Windows PC의 물리 모니터를 원격으로 켜고 끄며,<br/>
가상 디스플레이로 원격 데스크톱 세션을 끊김 없이 유지하는 경량 데몬 &amp; 모바일 컨트롤러

<p>
  <a href="#빠른-시작"><img src="https://img.shields.io/badge/Ubuntu-Wayland%20%7C%20X11-E95420?logo=ubuntu&logoColor=white" alt="Ubuntu" height="20" /></a>
  <a href="#빠른-시작"><img src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?logo=windows&logoColor=white" alt="Windows" height="20" /></a>
  <a href="#2-ios-앱--위젯--제어-센터"><img src="https://img.shields.io/badge/iOS-17%2B%20App%20%26%20Widgets-000000?logo=apple&logoColor=white" alt="iOS" height="20" /></a>
  <a href="#한눈에-보는-작동-방식"><img src="https://img.shields.io/badge/Relay-Cloudflare%20Workers-F38020?logo=cloudflare&logoColor=white" alt="Cloudflare Relay" height="20" /></a>
  <a href="docs/benchmarks.md"><img src="https://img.shields.io/badge/Rust-Native%20Binary-CE422B?logo=rust&logoColor=white" alt="Rust Native Binary" height="20" /></a>
</p>

[핵심 기능](#왜-away-mode인가요) · [빠른 시작](#빠른-시작) · [사용 매뉴얼](#사용-매뉴얼) · [CLI &amp; 자동화](#cli-ssh-webhook-mcp) · [설정 가이드](#설정-및-관리)

</div>

---

## 왜 Away Mode인가요?

원격 데스크톱(RustDesk, Sunshine 등)으로 PC에 접속할 때, **물리 모니터가 켜져 있으면** 전력 낭비와 화면 노출이 걱정됩니다. 반대로 **모니터를 그냥 끄면** OS가 디스플레이 연결 해제로 인식해 원격 화면이 멈추거나 해상도가 무너집니다.

**Away Mode**는 이 문제를 깔끔하게 해결합니다.

- **끊김 없는 가상 화면 전환**: 물리 모니터를 끄기 전에 가상 디스플레이(`vkms` / Mutter `Meta-0` / Windows 가상 디스플레이)를 주 모니터로 **먼저 활성화**한 뒤 물리 출력을 차단해 원격 세션을 그대로 유지합니다.
- **VPN·포트포워딩 없는 원격 제어**: Cloudflare Workers 릴레이(`away-mode-relay`)에 아웃바운드 WebSocket으로 연결되므로, 집 밖에서도 iOS 앱·위젯·웹(PWA)으로 즉시 모니터를 켜고 끌 수 있습니다.
- **외출·귀가 위치 자동화**: iOS 앱의 지오펜싱(`CoreLocation`)으로 집을 나서면 자동으로 모니터를 끄고, 돌아오면 자동으로 켭니다.
- **본체 앞 즉시 복구 (Failsafe)**: 네트워크가 끊기거나 배터리가 없어도 본체 앞 물리 키보드·마우스만으로 즉시 화면을 복구합니다.
- **절전 방지 및 안전 초기화**: 모니터가 꺼진 동안 PC가 잠들지 않도록 절전을 방지하고, 데몬 시작·재부팅 시 항상 모니터 ON(`NORMAL`) 상태로 안전하게 초기화합니다.

---

## 한눈에 보는 작동 방식

Away Mode는 상태 머신과 API에서 **`NORMAL` = 모니터 ON**, **`REMOTE` = 모니터 OFF**로 동작합니다.

```mermaid
flowchart LR
    subgraph Clients["어디서나 제어"]
        IOS["iOS 앱 / 위젯 / 제어 센터<br/>(QR 페어링 &amp; 지오펜싱)"]
        PWA["웹 앱 (PWA)"]
        CLI["CLI / SSH / AI 에이전트(MCP)"]
        PHYS["본체 앞 물리 키보드·마우스<br/>(비상 복구 Failsafe)"]
    end

    RELAY["Cloudflare 릴레이<br/>(away-mode-relay)"]

    subgraph Daemon["PC 데몬 (away-mode)"]
        DISP["Display 전환<br/>(가상 디스플레이 ↔ 물리 모니터)"]
        PWR["Power 관리<br/>(절전 방지 및 복원)"]
        SAFE["Failsafe 감시<br/>(물리 입력만 인식)"]
    end

    IOS <-->|"WebSocket / HTTPS"| RELAY
    PWA <-->|"WebSocket / HTTPS"| RELAY
    RELAY <-->|"아웃바운드 WebSocket"| Daemon
    CLI -->|"Unix 소켓 / Webhook / stdio"| Daemon
    PHYS -->|"즉시 모니터 ON"| SAFE
```

---

## 빠른 시작

### Ubuntu Desktop

터미널에서 한 줄 명령어로 설치 및 업데이트할 수 있습니다. (Python이나 `git` 없이 Cloudflare R2에서 검증된 네이티브 Rust 단일 바이너리를 내려받아 `systemd --user` 서비스, `input`/RAPL udev 규칙, `vkms` 가상 디스플레이, 앱 목록 등록까지 자동으로 구성합니다.)

```bash
curl -fsSL https://away-mode-relay.outshinelee.workers.dev/install.sh | bash
```

### Windows 10 / 11 (PowerShell)

PowerShell에서 한 줄 명령어로 설치 및 업데이트할 수 있습니다. (별도 Python 설치 없이 Cloudflare R2에서 네이티브 Rust 단일 바이너리를 내려받아 시작 프로그램 등록 및 백그라운드 데몬을 실행합니다.)

```powershell
irm https://away-mode-relay.outshinelee.workers.dev/install.ps1 | iex
```

<details>
<summary>수동 설치 및 제거 방법 보기</summary>

- **저장소 클론 후 직접 설치**:
  - Ubuntu: `./scripts/install.sh`
  - Windows: `.\scripts\install.ps1`
- **제거**:
  - 기본 제거: `away-mode uninstall`
  - 설정 파일 및 udev 규칙까지 완전 제거: `away-mode uninstall --purge`

</details>

---

## 사용 매뉴얼

### 1. 기기 연결 (QR &amp; 6자리 코드 페어링)

1. 처음 설치를 마치면 터미널에 QR 코드와 6자리 숫자가 **자동으로 표시**됩니다. (나중에 다시 띄우려면 PC 상단 트레이의 **기기 연결**을 누르거나 `away-mode pair`를 실행하세요.)
2. iPhone 앱 또는 웹 앱(PWA)에서 QR을 스캔한 뒤, PC에 표시된 6자리 일회용 코드를 입력합니다.
   - 기본 릴레이를 사용 중이라면 QR 스캔을 건너뛰고 6자리 코드만 입력해도 연결됩니다.

---

### 2. iOS 앱 · 위젯 · 제어 센터

#### 대시보드 &amp; 절감 리포트
- **모니터 전원 스위치**: 스위치로 물리 모니터를 켜거나 끕니다. 카드 일러스트와 표시등이 PC에서 확인한 실제 상태에 맞춰 바뀝니다.
- **오늘 절감 &amp; 차트**: 카드 아래 **오늘 절감** 줄에는 누적 OFF 시간이 초 단위로 표시되며, 예상 절감 전력량과 금액(모니터 1대 소비 전력 차이 `30 W`, 전기 단가 `200원/kWh` 기준 24시간 약 `0.72 kWh` / `144원`)이 4초마다 번갈아 표시됩니다.
  - 이 줄을 누르면 **오늘 시간대별 기록**과 **최근 7일 날짜별 기록** 차트를 볼 수 있습니다. 막대를 선택하면 해당 구간의 꺼진 시간이 표시됩니다.
  - 새 릴레이는 PC마다 OFF 구간을 서버에 저장하므로 iPhone 앱이 닫혀 있어도 기록이 유지됩니다. (기존 릴레이 연결 시에는 앱·위젯이 확인한 구간을 사용합니다.)
- **PC 이름 변경**: **설정 및 로그 → 등록된 PC**에서 선택 중인 PC와 관계없이 각 항목 옆 **이름 변경**으로 바로 수정할 수 있습니다.

#### 위치 기반 자동화 (지오펜싱)
1. **자동화 설정**에서 주소·장소를 검색하거나 **현재 위치 사용**을 누른 뒤, 지도를 끌어 가운데 핀을 집 위치에 맞춥니다.
2. 감지 반경(기본 `150m`)과 **외출 시 모니터 끄기**, **귀가 시 모니터 켜기** 옵션을 선택하고 저장합니다.
3. 백그라운드에서 외출·귀가를 안정적으로 감지하려면 iPhone **설정 → Away Mode → 위치**에서 접근 권한을 **항상**, **정확한 위치**를 **켬**으로 설정하세요.

#### 위젯 &amp; 제어 센터 (iOS 18+)
- 홈 화면의 **PC 상태** 위젯과 iOS 18 이상 제어 센터의 **PC 모니터** 스위치로 앱에서 마지막으로 선택한 PC를 바로 제어할 수 있습니다.
- 모니터가 꺼져 있으면 위젯에서도 경과 시간이 실시간으로 올라갑니다.

#### Xcode 빌드 &amp; 시뮬레이터 없는 미리보기
- **Xcode 빌드**: iOS 17 이상에서 [Away Mode 프로젝트](ios/AwayMode.xcodeproj)를 Xcode 16 이상으로 엽니다. 실기기 설치 시 `AwayMode`와 `AwayModeWidgets` 타깃에 동일한 개발 팀을 선택하고 두 타깃의 **App Groups**에 같은 그룹을 등록하세요.
  - `AWAY_BUNDLE_ID`, `AWAY_APP_GROUP` 빌드 설정으로 계정에 맞는 식별자를 지정할 수 있습니다.
  - XcodeGen 사용 시 `ios/` 디렉터리에서 `xcodegen generate`로 프로젝트를 재생성할 수 있습니다.
- **브라우저 미리보기**: Mac이나 Xcode 없이도 [브라우저 디자인 미리보기](docs/design/monitor-preview.html)를 열면 샘플 PC의 ON/OFF, 위젯, 일간·주간 차트를 즉시 확인할 수 있습니다. 실제 SwiftUI 화면은 Xcode에서 `DashboardView.swift`, `UsageView.swift`, `AwayModeWidgets.swift`의 Canvas 미리보기로 확인 가능합니다.

<details>
<summary>iOS 클라이언트 통신 방식 참고</summary>

- 실시간 대시보드는 WebSocket(`/ws/client`)을 사용합니다.
- 위젯은 Bearer 인증을 사용하는 `GET /api/device/:deviceId/status`로 상태를 조회하며, 기존 릴레이가 404를 반환하면 WebSocket의 첫 상태를 읽습니다.
- 자동화와 제어 센터 로그는 릴레이에 요청을 전달한 시점과 PC가 목표 모드를 보고한 시점을 구분해 기록합니다.

</details>

---

### 3. 본체 앞 비상 복구 (Failsafe)

원격에서 모니터를 끈 뒤 네트워크가 끊겼거나 본체 앞에 돌아왔을 때, **실제 물리 입력 장치**로 즉시 모니터를 켤 수 있습니다.

| 복구 수단 | 동작 | 비고 |
| :--- | :--- | :--- |
| **물리 키보드 `ESC`** | `2.5초` 이내 **3회** 연속 입력 | 기본 활성화 |
| **물리 마우스 우클릭** | `2.5초` 이내 **5회** 연속 클릭 | `BTN_RIGHT` 감지 |
| **단축키** | **`Ctrl + Alt + M`** | 즉시 복구 |

> [!NOTE]
> `evdev` 기반으로 `uinput`, RustDesk, Sunshine, `BUS_VIRTUAL` 등 **가상 입력 장치는 자동으로 제외**하므로 원격 제어 중 실수로 모니터가 켜지지 않습니다. 또한 무선 키보드·마우스 수신기를 뺐다 다시 꽂아도 크래시 없이 자동으로 재감시합니다.

---

### 4. CLI · SSH · Webhook · MCP

#### 터미널 &amp; SSH 원격 제어
SSH로 접속한 환경(PC 또는 모바일 SSH 앱)에서는 추가 포트나 토큰 없이 로컬 Unix 소켓(`/run/user/$UID/away-mode.sock`)을 통해 즉시 제어할 수 있습니다.

```bash
# 로컬 / SSH 세션 내부에서 제어
away-mode on        # 모니터 끄기 (Away Mode 시작)
away-mode off       # 모니터 켜기 (Away Mode 종료)
away-mode toggle    # ON/OFF 전환
away-mode status    # 현재 상태, 실시간 전력/온도/팬 속도 및 절감 요약 확인
away-mode history   # 일간·주간·월간·분기 전력 절감 기록 확인
away-mode fans      # 팬 속도(RPM/%) 및 제어 가능 여부 확인
away-mode set-fan amdgpu:1 manual 50   # 특정 팬 속도 수동 설정 (0~100%)
away-mode set-fan all auto             # 모든 팬 자동 제어 복원
away-mode pair      # 6자리 페어링 코드 & QR 출력
away-mode gui       # GUI 설정 창 열기

# 원격 PC/모바일에서 SSH 원라이너로 즉시 실행
ssh <user>@<host> away-mode on
ssh <user>@<host> away-mode off
ssh <user>@<host> away-mode status
```

#### 로컬 / 사설망 HTTP Webhook (선택 사항)
릴레이 외에도 로컬 네트워크나 Tailscale 등 사설 VPN 내부에서 직접 HTTP Webhook을 호출할 수 있습니다. (`allowed_cidrs` 및 `X-Token` 헤더 상수 시간 검증 적용)

```bash
curl -X POST "http://<로컬_또는_사설망_IP>:8765/webhook?state=on" \
  -H "X-Token: <YOUR_TOKEN>"
```

#### AI 에이전트 연동 (MCP 서버)
Claude, Gemini, GPT 등 MCP 호환 클라이언트에 `away-mode mcp` (또는 `away-mode-mcp`)를 stdio 서버로 등록하면 AI 에이전트가 모니터 상태를 조회하고 제어할 수 있습니다.

- 제공 도구: `away_mode_status`, `away_mode_on`, `away_mode_off`, `away_mode_toggle`, `away_mode_set_power_profile`, `away_mode_set_fan`

---

## 설정 및 관리

설치 시 설정 파일과 랜덤 `X-Token`, 기본 Cloudflare 릴레이 주소가 자동 생성됩니다.

- **Linux 설정 경로**: `~/.config/away-mode/config.toml`
- **Windows 설정 경로**: `%APPDATA%\away-mode\config.toml`
- **GUI로 간편하게 수정**: 상단 트레이의 **설정...** 또는 앱 목록의 **Away Mode**(`away-mode gui`)에서 자동 시작, 가상 디스플레이, Failsafe 횟수, 릴레이/토큰을 수정할 수 있습니다.

| 설정 섹션 | 주요 항목 | 설명 |
| :--- | :--- | :--- |
| `[display]` | `backend`, `physical_connector`, `virtual_connector`, `virtual_mode` | 디스플레이 백엔드(`auto`) 및 물리/가상 모니터 커넥터·해상도 |
| `[power]` | `inhibit_sleep`, `manage_gnome_power` | 원격 모드 중 `systemd-inhibit` 및 GNOME 절전 비활성화 여부 |
| `[failsafe]` | `enabled`, `right_click_count`, `esc_press_count`, `time_window_sec`, `keyboard_shortcut_enabled` | 물리 입력 비상 복구 활성화 및 입력 횟수·시간 창 설정 |
| `[server]` | `host`, `port`, `token`, `allowed_cidrs` | 로컬 HTTP Webhook 바인딩(`127.0.0.1:8765`), 인증 토큰, 허용 CIDR |
| `[tray]` | `enabled` | 시스템 트레이 아이콘 표시 여부 |
| `[relay]` | `url` | Cloudflare Workers 릴레이 URL |

---

## 개발 및 테스트

```bash
# Rust 데몬 · CLI · MCP 단위 테스트 및 릴리스 빌드
cd rust && cargo test
cd rust && cargo build --release

# Cloudflare Workers 릴레이 타입체크 및 테스트
cd relay && npm run typecheck && npm test

# iOS 공유 모델 및 릴레이 통신 테스트 (Mac)
swift test --package-path ios
```

### 관련 문서
- [아키텍처 설명](아키텍쳐%20설명.md) — Rust 네이티브 구조, 상태 머신, 2단계 전환, 모듈 구조
- [성능 벤치마크](docs/benchmarks.md) — Python 대비 Rust 메모리·CPU·응답 속도 비교
- [iOS 클라이언트 기획·설계서](docs/ios-client-design.md) — iOS 앱, 위젯, 지오펜싱 설계 상세
- [브라우저 디자인 미리보기](docs/design/monitor-preview.html) — 설치 없이 UI/차트 확인

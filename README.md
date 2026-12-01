# away-mode

Ubuntu PC의 모니터를 원격으로 켜고 끄는 도구입니다. 모니터를 끄면 가상 화면으로 원격 작업을 이어갈 수 있습니다. 절전 방지, 키보드·마우스를 통한 화면 복구, 위치 기반 자동화를 지원합니다.

## 주요 기능

- **FR-01. 모니터 켜기·끄기**
  - `away-mode on`은 Away Mode를 시작해 **모니터 OFF**, `away-mode off`는 종료해 **모니터 ON**으로 전환합니다. API의 `mode` 값은 각각 `REMOTE`, `NORMAL`입니다.
  - 모니터를 끌 때 **가상 디스플레이(`vkms` 또는 Mutter `Meta-0`)를 주 모니터로 먼저 활성화한 뒤 물리 모니터 출력을 차단**해 원격 세션을 유지합니다.
  - `systemd-inhibit` 및 GNOME 전원 설정(`gsettings`)을 통한 절전 방지 및 복원
- **FR-02. 물리 입력 기반 비상 복구 (Failsafe)**
  - `evdev`를 통해 가상 입력 장치(`uinput`, RustDesk, Sunshine, `BUS_VIRTUAL` 등)를 제외하고 **실제 물리 마우스/키보드**만 감시
  - `2.5초` 이내 물리 키보드 `ESC` `3회` 또는 물리 마우스 우클릭(`BTN_RIGHT`) `5회` 연속 감지 시 모니터 켜기
  - 물리 키보드 `Ctrl + Alt + M` 단축키로 모니터 켜기
  - 무선 수신기 분리/재연결 시 크래시 없이 자동 재감시
- **FR-03. Cloudflare 릴레이 기반 원격 제어 및 위치 자동화 (기본)**
  - 별도 VPN(Tailscale)이나 `cloudflared`·포트포워딩 없이 **Cloudflare Workers 릴레이(`away-mode-relay`)**로 아웃바운드 WebSocket 연결
  - QR 스캔 + 6자리 일회용 코드 페어링으로 **iOS 앱** 및 **웹 앱(PWA)**에서 실시간 상태 확인 및 ON/OFF 조작
  - iOS 앱(`CoreLocation` 지오펜싱)을 통한 외출 시 자동 OFF / 귀가 시 자동 ON 지원
  - *(선택 사항)* 로컬/사설망에서 직접 호출하는 HTTP Webhook(`/webhook?state=on|off`, `X-Token` 인증)도 함께 내장
- **FR-04. 세션 및 재부팅 안전성**
  - `systemd --user` 서비스로 GUI 세션 컨텍스트(`DISPLAY`, `WAYLAND_DISPLAY`, `DBUS_SESSION_BUS_ADDRESS`) 유지 및 비정상 종료 시 자동 재시작
  - 데몬 시작/재부팅 시 **모니터 ON**으로 초기화

## 설치 및 실행

**Ubuntu Desktop:**
한 줄 명령어로 설치/업데이트할 수 있습니다 (`systemd --user`, `input` 그룹/udev, `vkms`, 앱 목록 자동 등록):

```bash
curl -fsSL https://away-mode-relay.outshinelee.workers.dev/install.sh | bash
```

**Windows 10 / 11 (PowerShell):**
한 줄 명령어로 설치/업데이트할 수 있습니다 (Python 3 확인/설치, 시작 프로그램 등록, 백그라운드 데몬 및 시스템 트레이 실행):

```powershell
irm https://away-mode-relay.outshinelee.workers.dev/install.ps1 | iex
```

*(직접 클론해서 설치하려면 Ubuntu는 `./scripts/install.sh`, Windows는 `.\scripts\install.ps1`을 실행하세요. 제거는 `away-mode uninstall` 또는 `away-mode uninstall --purge`로 가능합니다.)*

## 설정 (`~/.config/away-mode/config.toml`)

설치 시 `~/.config/away-mode/config.toml`과 랜덤 `X-Token`이 자동 생성되며, `[relay] url`에 기본 Cloudflare 릴레이가 설정됩니다.  
상단 상태창의 **설정...** 또는 앱 목록의 **Away Mode**에서 자동 시작, 가상 디스플레이, Failsafe 횟수, 릴레이/토큰을 GUI로 수정할 수 있습니다.

## CLI, SSH & 선택적 로컬 Webhook 사용 예시

SSH로 접속한 환경(PC 또는 모바일 SSH 앱)에서는 추가 포트/토큰 없이 로컬 Unix 소켓(`/run/user/$UID/away-mode.sock`)을 통해 즉시 제어할 수 있습니다:

```bash
# SSH 세션 내부에서 수동 제어
away-mode on       # 모니터 끄기
away-mode off      # 모니터 켜기
away-mode toggle
away-mode status
away-mode pair     # 6자리 페어링 코드 & QR 출력

# 원격 PC/모바일에서 SSH 원라이너로 제어 (추가 연결 불필요)
ssh <user>@<host> away-mode on
ssh <user>@<host> away-mode off
ssh <user>@<host> away-mode status

# (선택) 로컬/사설망 직접 Webhook 호출 시
curl -X POST "http://<로컬_또는_사설망_IP>:8765/webhook?state=on" \
  -H "X-Token: <YOUR_TOKEN>"
```

## 테스트

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## iPhone에서 PC 제어하기

iOS 17 이상에서 [Away Mode 프로젝트](ios/AwayMode.xcodeproj)를 Xcode 16 이상으로 엽니다. 실기기 설치 시 `AwayMode`와 `AwayModeWidgets` 타깃에 같은 개발 팀을 선택하고 두 타깃의 App Groups에 같은 그룹을 등록하세요. 프로젝트 빌드 설정의 `AWAY_BUNDLE_ID`와 `AWAY_APP_GROUP`으로 계정에 맞는 식별자를 지정할 수 있습니다. XcodeGen을 사용할 때는 `ios/`에서 `xcodegen generate`로 프로젝트를 다시 생성할 수 있습니다.

1. 우분투 트레이의 **기기 연결** 또는 `away-mode pair`로 QR과 코드를 표시합니다. iPhone에서 QR을 스캔하고 PC에 표시된 6자리 숫자를 직접 입력합니다. 기본 릴레이는 스캔을 건너뛰고 코드만 입력해도 됩니다.
2. 대시보드의 **모니터 전원 스위치**로 모니터를 켜거나 끕니다. 그림의 화면과 표시등이 PC에서 확인한 상태에 맞춰 바뀝니다. 그림 아래 ‘모니터’ 오른쪽의 스위치에 ON/OFF가 표시됩니다. 모니터 1대의 소비 전력 차이를 30 W, 전기 단가를 200원/kWh로 가정하므로 24시간이면 0.72 kWh, 약 144원입니다.
3. **설정 및 로그 → 등록된 PC**에서 이름을 바꿀 PC 옆의 **이름 변경**을 누릅니다. 선택 중인 PC와 관계없이 목록에서 바로 수정할 수 있습니다.
4. **자동화 설정**에서 주소나 장소를 검색하거나 **현재 위치 사용**을 누른 뒤, 지도를 끌어 가운데 핀을 집 위치에 맞춥니다. 반경(기본 150m)과 **외출 시 모니터 끄기**, **귀가 시 모니터 켜기**를 선택하고 저장하세요. 외출·귀가를 감지하려면 iPhone의 위치 접근을 **항상**으로 설정하고 **정확한 위치**를 켜세요.
5. 홈 화면의 **PC 상태** 위젯과 iOS 18 이상의 제어 센터 **PC 모니터** 스위치로 앱에서 마지막으로 선택한 PC의 모니터를 제어할 수 있습니다. 모니터가 꺼져 있으면 위젯에서도 경과 시간이 올라갑니다.

카드 아래 **오늘 절감** 한 줄에는 누적 시간이 초 단위로 표시되고, 옆의 예상 절감 전력량과 금액이 4초마다 바뀝니다. 이 줄을 누르면 오늘의 시간대별 기록과 최근 7일의 날짜별 기록을 볼 수 있습니다. 막대를 선택하면 해당 구간의 꺼진 시간이 표시됩니다. 새 릴레이는 PC마다 OFF 구간을 저장해 iPhone 앱이 닫혀 있어도 기록합니다. 기존 릴레이에 연결하면 앱과 위젯은 이 iPhone에서 확인한 구간을 사용합니다.

### 시뮬레이터 없이 화면 보기

[브라우저 디자인 미리보기](docs/design/monitor-preview.html)를 열어 예시 PC의 ON/OFF, 위젯과 일간·주간 차트를 확인하세요. 설치나 서버 실행 없이 동작합니다. 실제 SwiftUI 화면은 Xcode에서 `DashboardView.swift`, `UsageView.swift`, `AwayModeWidgets.swift`의 Canvas 미리보기로 확인할 수 있습니다. 샘플 PC가 준비되어 있어 페어링이 필요 없습니다.

실시간 대시보드는 WebSocket을 사용합니다. 위젯은 Bearer 인증을 사용하는 `GET /api/device/:deviceId/status`로 조회하며, 기존 릴레이가 404를 반환하면 WebSocket의 첫 상태를 읽습니다. 자동화와 제어 센터 로그는 릴레이에 요청을 전달한 경우와 PC가 목표 모드를 보고한 경우를 구분합니다.

공유 모델과 릴레이 통신 테스트는 Mac에서 `swift test --package-path ios`로 실행합니다. [iOS 클라이언트 기획·설계서](docs/ios-client-design.md)

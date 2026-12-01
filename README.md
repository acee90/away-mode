# away-mode

Ubuntu Desktop 원격 제어 모드 전환(`NORMAL` ↔ `REMOTE`), 절전 방지, 물리 입력 기반 비상 복구(Failsafe), 사설 VPN(Tailscale) Webhook 자동화를 제공하는 경량 데몬 및 CLI입니다.

## 주요 기능

- **FR-01. 원격 제어 모드 수동 전환 (`NORMAL` ↔ `REMOTE`)**
  - `away-mode on` / `off` / `toggle` / `status` (멱등성 보장)
  - `REMOTE` 진입 시 **가상 디스플레이를 주 모니터(Primary)로 먼저 활성화한 뒤 물리 모니터 출력을 차단**하여 원격 세션 끊김 및 물리 모니터 절전 해제 방지
  - `systemd-inhibit` 및 GNOME 전원 설정(`gsettings`)을 통한 절전 방지 및 복원
- **FR-02. 물리 입력 기반 비상 복구 (Failsafe)**
  - `evdev`를 통해 가상 입력 장치(`uinput`, RustDesk, Sunshine, `BUS_VIRTUAL` 등)를 제외하고 **실제 물리 마우스/키보드**만 감시
  - `2.5초` 이내 물리 마우스 우클릭(`BTN_RIGHT`) `5회` 연속 감지 시 즉시 `NORMAL` 복귀
  - 물리 키보드 `Ctrl + Alt + M` 단축키로 즉시 `NORMAL` 복귀
  - 무선 수신기 분리/재연결 시 크래시 없이 자동 재감시
- **FR-03. 위치 기반 자동 전환 Webhook**
  - `X-Token` 헤더 검증 및 CIDR 대역 제한(기본 `100.64.0.0/10` Tailscale CGNAT, `127.0.0.0/8`, 사설 IP 대역)
  - `POST` 또는 `GET` `/webhook?state=on` / `/webhook?state=off`
- **FR-04. 세션 및 재부팅 안전성**
  - `systemd --user` 서비스로 GUI 세션 컨텍스트(`DISPLAY`, `WAYLAND_DISPLAY`, `DBUS_SESSION_BUS_ADDRESS`) 유지 및 비정상 종료 시 자동 재시작
  - 데몬 시작/재부팅 시 항상 `NORMAL` 상태로 초기화

## 설치 및 실행

한 줄 명령어로 우분투 서버(`away-mode`)를 바로 설치할 수 있습니다:

```bash
curl -fsSL https://away-mode-relay.outshinelee.workers.dev/install.sh | bash
```

*(직접 클론해서 설치하려면 `./scripts/install.sh`를 실행하세요.)*

물리 입력 장치(`/dev/input/event*`) 감지를 위해 `input` 그룹 권한이 필요합니다:

```bash
sudo usermod -aG input "$USER"
sudo cp systemd/99-away-mode-input.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger
# 재로그인 필요
```

## 설정 (`~/.config/away-mode/config.toml`)

`away-mode init-config` 실행 시 랜덤 `X-Token`과 함께 기본 설정 파일이 생성됩니다.
Tailscale Webhook을 외부(스마트폰)에서 호출하려면 `[server]`의 `host`를 Tailscale IP(예: `100.x.y.z`) 또는 `0.0.0.0`으로 설정하세요.

## CLI, SSH & Webhook 사용 예시

SSH로 접속한 환경(PC 또는 모바일 SSH 앱)에서는 추가 포트/토큰 없이 로컬 Unix 소켓(`/run/user/$UID/away-mode.sock`)을 통해 즉시 제어할 수 있습니다:

```bash
# SSH 세션 내부에서 수동 제어
away-mode on
away-mode off
away-mode toggle
away-mode status

# 원격 PC/모바일에서 SSH 원라이너로 제어 (추가 연결 불필요)
ssh <user>@<host> away-mode on
ssh <user>@<host> away-mode off
ssh <user>@<host> away-mode status

# Tailscale 내부망 Webhook 호출 (외출 시)
curl -X POST "http://100.x.y.z:8765/webhook?state=on" \
  -H "X-Token: <YOUR_TOKEN>"

# 귀가 시
curl -X POST "http://100.x.y.z:8765/webhook?state=off" \
  -H "X-Token: <YOUR_TOKEN>"
```

## 테스트

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## iPhone에서 PC 제어하기

iOS 17 이상에서 [Away Mode 프로젝트](ios/AwayMode.xcodeproj)를 Xcode 16 이상으로 엽니다. 실기기 설치 시 `AwayMode`와 `AwayModeWidgets` 타깃에 같은 개발 팀을 선택하고 두 타깃의 App Groups에 같은 그룹을 등록하세요. 프로젝트 빌드 설정의 `AWAY_BUNDLE_ID`와 `AWAY_APP_GROUP`으로 계정에 맞는 식별자를 지정할 수 있습니다. XcodeGen을 사용할 때는 `ios/`에서 `xcodegen generate`로 프로젝트를 다시 생성할 수 있습니다.

1. 우분투 트레이의 **기기 연결** 또는 `away-mode pair`로 QR과 코드를 표시합니다. iPhone에서 QR을 스캔하고 PC에 표시된 6자리 숫자를 직접 입력합니다. 기본 릴레이는 스캔을 건너뛰고 코드만 입력해도 됩니다.
2. 대시보드에서 PC의 온라인 상태와 마지막 변경을 확인하고 **REMOTE 켜기** 또는 **NORMAL 복귀**를 누릅니다. **설정 및 로그**에서 다른 PC를 추가하거나 별칭과 최근 실행 기록을 확인할 수 있습니다.
3. **집 위치 자동화**에서 PC마다 집 위치와 반경, 외출·귀가 동작을 저장합니다. 기본 반경은 150m입니다. iPhone에서 위치 접근을 **항상**으로 설정하고 **정확한 위치**를 켜세요. 자동화 결과 알림은 선택할 수 있습니다.
4. 홈 화면의 **PC 상태** 위젯과 iOS 18 이상의 제어 센터 **PC 원격 모드** 토글은 앱에서 마지막으로 선택한 PC를 사용합니다. 위젯에는 상태를 조회한 시각이 표시됩니다.

실시간 대시보드는 WebSocket을 사용합니다. 위젯은 Bearer 인증을 사용하는 `GET /api/device/:deviceId/status`로 조회하며, 기존 릴레이가 404를 반환하면 WebSocket의 첫 상태를 읽습니다. 자동화와 제어 센터 로그는 릴레이에 요청을 전달한 경우와 PC가 목표 모드를 보고한 경우를 구분합니다.

공유 모델과 릴레이 통신 테스트는 Mac에서 `swift test --package-path ios`로 실행합니다. [iOS 클라이언트 기획·설계서](docs/ios-client-design.md)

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

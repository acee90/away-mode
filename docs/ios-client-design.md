# Away Mode iOS 클라이언트 앱 기획서 및 설계서

## 1. 프로젝트 개요

- **목적:** iPhone에서 우분투 PC의 모니터를 켜거나 끄고 외출·귀가 시 이를 자동화한다. 화면의 **모니터 ON**과 **모니터 OFF**는 릴레이의 `NORMAL`, `REMOTE`에 각각 대응한다.
- **대상 환경:** iOS 17.0+ (Swift 5.9+, SwiftUI)
- **연동 백엔드:** 기존 Cloudflare Workers + Durable Objects 릴레이 (`https://away-mode-relay.outshinelee.workers.dev`) 및 우분투 `away-mode` 데몬

---

## 2. 핵심 기능 명세 (Functional Requirements)

### F-01. QR 스캔 + 6자리 코드 페어링
- 사용자는 우분투 트레이(`기기 연결 (QR / 페어링 코드)...`) 또는 `away-mode pair`에서 표시된 QR 코드를 앱 내 카메라로 스캔한다.
- **보안 원칙:** QR 코드에는 릴레이 베이스 URL만 포함되며, 6자리 일회용 페어링 코드는 사용자가 직접 입력해 연결을 확정한다.
- `POST /api/pair/claim` 성공 시 발급받은 `deviceId`와 `clientToken`을 iOS Keychain에 저장한다.

### F-02. 실시간 상태 모니터링 & 원터치 제어
- 앱 포그라운드 진입 시 `wss://<relay>/ws/client` WebSocket에 연결해 실시간 상태를 수신한다.
- 표시 항목:
  - 우분투 PC 온라인/오프라인 여부 (`deviceOnline`)
  - 모니터 ON/OFF. 오늘 누적 OFF 시간과 예상 절감 전력량·금액(30 W, 200원/kWh 가정)
  - 마지막 전환 사유 및 시각 (`lastReason`, `lastChangedAt`)
- 조작 기능:
  - 전원 스위치로 제어하고 PC가 보고한 상태에 맞춰 벡터 모니터의 화면과 표시등을 밝히거나 끈다.
  - 오프라인과 응답 대기 중에는 중복 조작을 막고 연결 상태를 표시한다.
  - 카드 아래 **오늘 절감** 한 줄에서 꺼둔 시간을 시:분:초로 표시하고 옆에서 절감 전력량과 예상 금액을 번갈아 보여준다. 누르면 시간대별 또는 최근 7일간의 상세 통계를 볼 수 있다.

### F-03. 위치 기반 백그라운드 자동 전환 (Geofencing)
- 주소·장소 검색이나 현재 위치로 지도를 이동한 뒤, 지도를 끌어 중앙 핀으로 집 위치를 지정한다. 반경은 기본 `150m`, 설정 범위는 `100m ~ 500m`이다.
- `CoreLocation`의 `CLCircularRegion` 모니터링을 등록해 **앱이 백그라운드이거나 완전 종료된 상태에서도** 영역 진입/이탈 이벤트를 수신한다:
  - **외출 감지 (`didExitRegion`):** `POST /api/device/<deviceId>/command` (`{"action": "on"}`) 호출 → 모니터 끄기
  - **귀가 감지 (`didEnterRegion`):** `POST /api/device/<deviceId>/command` (`{"action": "off"}`) 호출 → 모니터 켜기
- **안전 장치:**
  - 자동 전환 마스터 ON/OFF 토글 제공
  - 외출·귀가 동작을 개별 설정. 외출할 때만 모니터를 자동으로 끌 수 있다.
  - 로컬 알림에 요청 전달 또는 모니터 상태 확인 결과를 표시한다.

### F-04. 기기 관리 및 실행 로그
- 등록된 PC 목록의 각 행에서 이름을 변경한다. 연결 해제와 최근 수동·자동 전환 기록은 선택한 PC를 기준으로 한다.

---

## 3. 화면 설계 (UI/UX Flow)

```mermaid
flowchart LR
    Launch["앱 실행"] --> Check{"Keychain에<br/>페어링 정보 있음?"}
    Check -- "아니오" --> Pair["① 페어링 화면<br/>(QR 스캔 + 6자리 코드 입력)"]
    Pair -- "연결 성공" --> Main["② 메인 제어 화면<br/>(모니터 전원 스위치)"]
    Check -- "예" --> Main
    Main --> Geo["③ 위치 자동화 설정<br/>(지도 + 반경 + 외출/귀가 토글)"]
    Main --> Settings["④ 설정 및 로그<br/>(기기 정보 / 연결 해제 / 이력)"]
```

### 주요 화면 구성
1. **① 페어링 화면 (`PairingView`)**
   - 상단: 안내 문구 + `QR 코드 스캔` 버튼 (릴레이 URL 자동 입력)
   - 중단: 6자리 숫자 코드 입력 필드 (`482-910`) + `PC 연결하기` 버튼
   - 하단: 릴레이 URL 수동 입력(접힘/고급 설정)
2. **② 메인 제어 화면 (`DashboardView`)**
   - 상단 바: PC 이름 + 온라인/오프라인 상태 점 + 설정 아이콘
   - 벡터 그림 아래에 **모니터** 라벨을 두고 오른쪽 스위치에 **ON/OFF** 표시
   - 카드 안 **오늘 절감** 한 줄을 눌러 일간·주간 차트 열기
   - 하단 배너: 위치 자동화 활성 상태 요약 (예: `"집 지오펜싱 켜짐 · 반경 150m"`) → 탭 시 ③으로 이동
3. **③ 위치 자동화 설정 화면 (`GeofenceSettingsView`)**
   - MapKit 주소 검색, 현재 위치 사용, 중앙 핀과 반경 원이 있는 지도
   - 반경 슬라이더 (`100m ~ 500m`)
   - 스위치: `위치 자동 전환 사용`, `외출 시 모니터 끄기`, `귀가 시 모니터 켜기`, `전환 시 알림 받기`
   - 위치 권한 상태 안내 배너 (`"항상 허용"` 미설정 시 iOS 설정 앱 바로가기 버튼)
4. **④ 설정 및 로그 화면 (`SettingsView`)**
   - 연결된 `Device ID`, 릴레이 URL, 최근 자동/수동 전환 기록 리스트
   - `기기 연결 해제` 버튼 (Keychain 토큰 삭제 + 지오펜싱 해제)

---

## 4. 앱 아키텍처

```mermaid
flowchart TB
    subgraph UI["SwiftUI Views"]
        PV["PairingView"]
        DV["DashboardView"]
        GV["GeofenceSettingsView"]
        SV["SettingsView"]
    end

    subgraph State["Observable State"]
        VM["AwayModeStore (@Observable)"]
    end

    subgraph Services["Core Services"]
        WS["RelayWebSocketClient<br/>(URLSessionWebSocketTask)"]
        API["RelayHTTPClient<br/>(URLSession)"]
        GEO["GeofenceManager<br/>(CLLocationManager)"]
        KC["KeychainStore"]
        NOTI["NotificationService"]
    end

    PV & DV & GV & SV --> VM
    VM --> WS
    VM --> API
    VM --> GEO
    VM --> KC
    GEO -->|"백그라운드 진입/이탈"| API
    GEO --> NOTI
    API --> KC
    WS --> KC
```

### 디렉터리 구조 (예정)
```text
ios/
├── project.yml                  # XcodeGen 프로젝트 정의
└── AwayMode/
    ├── AwayModeApp.swift        # AppDelegate(백그라운드 위치 이벤트 수신) + 진입점
    ├── Models/
    │   ├── PairingCredentials.swift
    │   ├── DeviceState.swift
    │   └── GeofenceConfig.swift
    ├── Services/
    │   ├── KeychainStore.swift
    │   ├── RelayHTTPClient.swift
    │   ├── RelayWebSocketClient.swift
    │   ├── GeofenceManager.swift
    │   └── NotificationService.swift
    ├── Store/
    │   └── AwayModeStore.swift
    └── Views/
        ├── PairingView.swift
        ├── QRScannerView.swift
        ├── DashboardView.swift
        ├── GeofenceSettingsView.swift
        └── SettingsView.swift
```

---

## 5. 통신 시퀀스 및 API 명세

### 5.1 기존 Cloudflare Relay API 활용
현재 배포된 [relay/src/index.ts](../relay/src/index.ts)와 그대로 연동한다.

| 용도 | Method / Path | 인증 | 요청 / 응답 |
| :--- | :--- | :--- | :--- |
| 페어링 확정 | `POST /api/pair/claim` | 없음 (일회용 6자리 코드) | Req: `{"code": "482-910"}` → Res: `{"deviceId", "clientToken"}` |
| 실시간 상태·제어 | `GET /ws/client?device_id=...&token=...` | Query `token` | Server→Client: `{"type":"state","deviceOnline":true,"mode":"NORMAL",...}`<br/>Client→Server: `{"type":"command","action":"on"\|"off"\|"toggle"\|"status"}` |
| 백그라운드 원샷 명령 | `POST /api/device/:deviceId/command` | `Authorization: Bearer <clientToken>` | Req: `{"action": "on"\|"off"}` → Res: `{"ok": true, "action": "on"}` |

### 5.2 백그라운드 지오펜싱 동작 시퀀스

```mermaid
sequenceDiagram
    participant iOS as iOS CoreLocation
    participant App as AwayMode App (Background)
    participant Relay as Cloudflare Relay
    participant PC as Ubuntu away-mode

    iOS->>App: didExitRegion("home") (앱 자동 기상)
    App->>App: beginBackgroundTask()
    App->>App: Keychain에서 deviceId / clientToken 로드
    App->>Relay: POST /api/device/{id}/command {"action":"on"}
    Relay->>PC: WebSocket {"type":"command","action":"on"}
    PC->>PC: 가상 모니터 활성 -> 물리 모니터 OFF -> 절전 방지
    PC-->>Relay: WebSocket {"type":"state","mode":"REMOTE"}
    Relay-->>App: HTTP 200 {"ok": true}
    App->>iOS: 로컬 알림 발송 (외출 시 모니터 끄기 요청 결과)
    App->>App: endBackgroundTask()
```

### 5.3 릴레이 측 선택적 보강 포인트 (Phase 2)
- `GET /api/device/:deviceId/status` (`Bearer <clientToken>`): 위젯(WidgetKit)이나 단축어에서 WebSocket을 열지 않고 현재 상태만 조회할 수 있도록 REST 상태 엔드포인트 추가 권장.

---

## 6. iOS 권한, 보안 및 예외 처리 (Edge Cases)

### 6.1 필수 Info.plist 권한 및 Capabilities
- `NSCameraUsageDescription`: 우분투 PC의 페어링 QR 코드를 스캔하기 위해 필요
- `NSLocationWhenInUseUsageDescription`: 지도에서 집 위치를 설정하기 위해 필요
- `NSLocationAlwaysAndWhenInUseUsageDescription`: 앱이 꺼져 있어도 외출·귀가 시 모니터를 끄거나 켜기 위해 필요
- `UIBackgroundModes`: `location` (백그라운드 지오펜싱 기상용)

### 6.2 Keychain 접근성 설정
- `kSecAttrAccessibleAfterFirstUnlock` 사용 필수
  - `WhenUnlocked`로 저장하면 아이폰 화면이 잠긴 채 주머니에 넣고 외출할 때 백그라운드 지오펜싱이 `clientToken`을 읽지 못해 실패한다.

### 6.3 GPS 오차(Jitter) 및 네트워크 예외 대응
- **최소 반경 권장:** 도심 GPS 튐으로 인한 오작동을 막기 위해 기본 반경을 `150m`로 설정하고 최소값을 `100m`로 제한한다.
- **백그라운드 실행 시간 보장:** `didEnterRegion` / `didExitRegion` 콜백 진입 시 `UIApplication.shared.beginBackgroundTask`를 시작하고 HTTPS 응답 수신 후 종료한다.
- **네트워크 일시 단절(엘리베이터/지하주차장):** 외출 직후 LTE/5G 전환 중 요청이 실패하면 짧은 백오프(3초, 7초)로 최대 2회 재시도하고, 최종 실패 시 로컬 알림으로 사용자에게 수동 확인을 안내한다.
- **PC 오프라인 응답 (`HTTP 503 device_offline`):** `"집 PC가 오프라인이라 자동 전환에 실패했습니다."` 알림 표시.

---

## 7. 개발 마일스톤

| 단계 | 범위 | 주요 산출물 |
| :--- | :--- | :--- |
| **Phase 1 (MVP)** | QR 스캔 + 6자리 코드 페어링, Keychain 저장, WebSocket 실시간 상태 및 ON/OFF 제어 | `PairingView`, `DashboardView`, `RelayWebSocketClient`, `KeychainStore` |
| **Phase 2 (자동화)** | MapKit 집 위치/반경 설정, `CLCircularRegion` 백그라운드 지오펜싱, HTTPS 원샷 제어, 로컬 알림 | `GeofenceSettingsView`, `GeofenceManager`, `RelayHTTPClient`, `NotificationService` |
| **Phase 3 (고도화)** | 홈 화면 위젯(WidgetKit), iOS 18 제어 센터 토글(ControlWidget), 다중 PC 관리, 실행 로그 | `WidgetExtension`, `SettingsView` 로그 뷰 |

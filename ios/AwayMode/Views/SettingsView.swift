import SwiftUI

struct SettingsView: View {
    let device: PairingCredentials
    @Environment(AwayModeStore.self) private var store
    @State private var pairing = false
    @State private var renaming = false
    @State private var renameID: UUID?
    @State private var unpairing = false
    @State private var importingRoom = false
    @State private var roomLink = ""
    @State private var roomImportNotice: String?
    @State private var name = ""
    @State private var error: String?
    @State private var historyPeriod = 0 // 0=오늘, 1=7일, 2=30일

    private let telemetryColumns = [
        GridItem(.flexible(), spacing: 10),
        GridItem(.flexible(), spacing: 10),
        GridItem(.flexible(), spacing: 10),
    ]

    private var selectedProfileBinding: Binding<PowerProfileMode> {
        let current = PowerProfileMode(rawValue: store.state?.power?.profileMode ?? "adaptive") ?? .adaptive
        return Binding(
            get: { current },
            set: { store.setPowerProfile($0) }
        )
    }

    private var automationSummary: String {
        guard device.home.enabled else { return "꺼짐" }
        if store.geofences.isMonitoring(device.id) { return "켜짐 · 반경 \(Int(device.home.radius))m" }
        return store.geofences.canMonitor ? "영역 확인 중" : "위치 권한 확인 필요"
    }

    var body: some View {
        List {
            if let power = store.state?.power {
                Section("전력 · 온도 & 원격 프로필") {
                    Picker("원격 전력 모드", selection: selectedProfileBinding) {
                        ForEach(PowerProfileMode.allCases) { mode in
                            Text(mode.label).tag(mode)
                        }
                    }
                    .pickerStyle(.segmented)
                    .disabled(store.connection != .connected || store.state?.deviceOnline != true)

                    if power.profileMode == PowerProfileMode.adaptive.rawValue {
                        AdaptiveProfileStatus(power: power, state: store.state,
                                              connected: store.connection == .connected)
                    }

                    LazyVGrid(columns: telemetryColumns, spacing: 10) {
                        if let totalW = power.totalPowerW {
                            telemetryCell("본체 실측", String(format: "%.1f W", totalW))
                        }
                        if let cpuW = power.cpuPowerW {
                            telemetryCell("CPU (RAPL)", String(format: "%.1f W", cpuW))
                        } else {
                            telemetryCell("CPU (RAPL)", power.cpuRaplAvailable == true ? "측정 중" : "권한 필요")
                        }
                        if let gpuW = power.gpuPowerW {
                            telemetryCell("GPU (PPT)", String(format: "%.1f W", gpuW))
                        }
                        if let cpu = power.cpuPercent, let mem = power.memUsedPercent {
                            telemetryCell("CPU / RAM", "\(Int(cpu.rounded()))% / \(Int(mem.rounded()))%")
                        } else if let cpu = power.cpuPercent {
                            telemetryCell("CPU", String(format: "%.1f%%", cpu))
                        }
                        if let cpuT = power.cpuTempC {
                            telemetryCell("CPU 온도", String(format: "%.1f°C", cpuT))
                        }
                        if let gpuT = power.gpuTempC {
                            telemetryCell("GPU 온도", String(format: "%.1f°C", gpuT))
                        }
                    }
                    .padding(.vertical, 4)

                    if let stats = power.stats {
                        let summary: PowerPeriodSummary? = {
                            switch historyPeriod {
                            case 1: return stats.history?.week
                            case 2: return stats.history?.month
                            default: return stats.history?.today
                            }
                        }()
                        let onW = summary?.normalAvgW ?? stats.normalAvgW
                        let offW = summary?.remoteAvgW ?? stats.remoteAvgW
                        let deltaW = summary?.deltaW ?? stats.deltaW
                        let deltaPct = summary?.deltaPercent ?? stats.deltaPercent
                        let savedWh = summary?.savedWh ?? stats.savedWh ?? 0
                        let savedWon = summary?.savedWon ?? stats.savedWon ?? 0

                        VStack(alignment: .leading, spacing: 8) {
                            if stats.history != nil {
                                Picker("집계 기간", selection: $historyPeriod) {
                                    Text("오늘").tag(0)
                                    Text("7일").tag(1)
                                    Text("30일").tag(2)
                                }
                                .pickerStyle(.segmented)
                            }
                            HStack {
                                Text("ON vs OFF 절감 비교").font(.subheadline.weight(.semibold))
                                Spacer()
                                if let delta = deltaW, let pct = deltaPct {
                                    Text(String(format: "-%.1fW (-%d%%)", delta, pct))
                                        .font(.caption.weight(.bold))
                                        .foregroundStyle(.green)
                                }
                            }
                            if let onW, let offW {
                                Text(String(format: "모니터 ON 평균 %.1fW (+모니터 ~%.0fW) → REMOTE %.1fW",
                                            onW, stats.monitorEstW ?? 30, offW))
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Text(String(format: "누적 절약: %.0f Wh (약 %.0f원)", savedWh, savedWon))
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        .padding(.vertical, 2)
                    }
                }

                if let fans = power.fans, !fans.isEmpty {
                    let online = store.connection == .connected && store.state?.deviceOnline == true
                    Section("PC 팬 속도 & 제어") {
                        if power.fanFailsafeTriggered == true {
                            Label(
                                String(format: "고온 보호(%.0f°C)로 수동 팬 제어가 자동 모드로 복원되었습니다.", power.fanFailsafeTempC ?? 85),
                                systemImage: "thermometer.high"
                            )
                            .font(.caption)
                            .foregroundStyle(.orange)
                        }
                        ForEach(fans) { fan in
                            FanControlRow(fan: fan, online: online) { mode, percent in
                                store.setFan(fanId: fan.id, mode: mode, percent: percent)
                            }
                        }
                        if fans.contains(where: { $0.controllable && !$0.writable }) {
                            Text("일부 팬은 Linux hwmon 쓰기 권한(99-away-mode-hwmon.rules)이 필요합니다.")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }

            Section("자동화 (iOS 전용)") {
                NavigationLink {
                    GeofenceSettingsView(device: device)
                } label: {
                    LabeledContent("위치 기반 자동 OFF/ON", value: automationSummary)
                }
            }

            Section("등록된 PC · Web Room 동기화") {
                ForEach(store.roster.devices) { pc in
                    HStack {
                        Button { store.select(pc.id) } label: {
                            HStack {
                                Label(pc.name, systemImage: "desktopcomputer")
                                if pc.id == store.roster.selectedID {
                                    Image(systemName: "checkmark").accessibilityLabel("선택됨")
                                }
                                Spacer()
                            }.contentShape(Rectangle())
                        }
                        Button("이름 변경") {
                            renameID = pc.id
                            name = pc.name
                            error = nil
                            renaming = true
                        }
                        .font(.subheadline)
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .frame(minHeight: 44)
                        .accessibilityLabel("\(pc.name) 이름 변경")
                    }
                    .buttonStyle(.borderless)
                }
                Button { pairing = true } label: { Label("PC 추가", systemImage: "plus") }
                Button {
                    roomLink = ""
                    error = nil
                    roomImportNotice = nil
                    importingRoom = true
                } label: {
                    Label("Web Room 공유 링크 가져오기", systemImage: "link.badge.plus")
                }
                if let roomImportNotice { Text(roomImportNotice).font(.caption).foregroundStyle(.green) }
                if let error { Text(error).foregroundStyle(.red) }
            }

            Section("선택한 PC") {
                LabeledContent("PC 이름", value: store.selected?.name ?? device.name)
                if let state = store.state, state.hasReport {
                    if let changed = state.changedDate {
                        LabeledContent("마지막 변경", value: changed.formatted(date: .abbreviated, time: .shortened))
                    }
                    if let reason = state.changeSource { LabeledContent("전환 사유", value: reason) }
                }
                LabeledContent("기기 ID", value: device.deviceId).textSelection(.enabled)
                LabeledContent("릴레이", value: device.relay.absoluteString).textSelection(.enabled)
                Button("기기 연결 해제", role: .destructive) { unpairing = true }
            }

            Section("최근 실행 기록") {
                if store.records.isEmpty {
                    Text("아직 이 PC의 전환 기록이 없습니다.").foregroundStyle(.secondary)
                }
                ForEach(store.records.prefix(3)) { entry in
                    ViewThatFits(in: .horizontal) {
                        HStack {
                            ActivityTitle(entry: entry)
                            Spacer()
                            activityDate(entry)
                        }
                        VStack(alignment: .leading, spacing: 3) {
                            ActivityTitle(entry: entry)
                            activityDate(entry)
                        }
                    }
                }
                if !store.records.isEmpty {
                    NavigationLink(value: DashboardRoute.activity) {
                        LabeledContent("전체 기록 보기", value: "\(store.records.count)건")
                    }
                }
            }
        }
        .navigationTitle("세부 설정")
        .onAppear { store.refreshLog() }
        .sheet(isPresented: $pairing) { NavigationStack { PairingView() } }
        .alert("Web Room 가져오기", isPresented: $importingRoom) {
            TextField("https://.../room/...#...", text: $roomLink)
                .keyboardType(.URL)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            Button("취소", role: .cancel) {}
            Button("가져오기") {
                Task {
                    do {
                        let count = try await store.importRoom(link: roomLink)
                        roomImportNotice = "Room에서 PC \(count)대를 가져왔습니다."
                    } catch {
                        self.error = error.localizedDescription
                    }
                }
            }.disabled(roomLink.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        } message: {
            Text("Web UI의 ‘방 공유 링크 복사’로 얻은 URL을 붙여넣으면 등록된 PC 목록을 바로 동기화합니다.")
        }
        .alert("PC 이름 변경", isPresented: $renaming, presenting: renameID) { id in
            TextField("PC 이름", text: $name)
            Button("취소", role: .cancel) {}
            Button("저장") {
                do { try store.rename(name, id: id) } catch { self.error = error.localizedDescription }
            }.disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
        .confirmationDialog("\(device.name) 연결을 해제할까요?", isPresented: $unpairing, titleVisibility: .visible) {
            Button("연결 해제", role: .destructive) {
                do { try store.unpair(device.id) } catch { self.error = error.localizedDescription }
            }
        } message: { Text("이 iPhone에서 해당 PC의 페어링 정보와 실행 기록을 지우고 위치 자동화를 해제합니다.") }
    }

    private func telemetryCell(_ title: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.caption2).foregroundStyle(.secondary)
            Text(value).font(.subheadline.weight(.semibold)).monospacedDigit().lineLimit(1).minimumScaleFactor(0.8)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(8)
        .background(Color(uiColor: .secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 10))
    }

    private func activityDate(_ entry: ActivityRecord) -> some View {
        Text(entry.date.formatted(.dateTime.month().day().hour().minute()))
            .font(.caption).foregroundStyle(.secondary)
    }
}

private struct FanControlRow: View {
    let fan: FanTelemetry
    let online: Bool
    let onSet: (String, Int?) -> Void

    @State private var sliderValue: Double = 0
    @State private var isEditing = false

    private var rpmText: String {
        if let rpm = fan.rpm {
            return rpm > 0 ? "\(rpm) RPM" : "정지 (0 RPM)"
        }
        return "--"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text(fan.name).font(.subheadline.weight(.semibold))
                    HStack(spacing: 4) {
                        Text(rpmText)
                        if let pct = fan.percent {
                            Text("· \(pct)%")
                        }
                    }
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
                }
                Spacer()
                Text(fan.modeLabel)
                    .font(.caption.weight(.bold))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(
                        (fan.mode == "manual" ? Color.accentColor : Color.secondary).opacity(0.16),
                        in: Capsule()
                    )
                    .foregroundStyle(fan.mode == "manual" ? Color.accentColor : .secondary)
            }

            if fan.controllable && fan.writable {
                HStack(spacing: 10) {
                    Button("자동") {
                        onSet("auto", nil)
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .tint(fan.mode == "auto" ? .accentColor : .secondary)
                    .disabled(!online)

                    Slider(
                        value: $sliderValue,
                        in: 0...100,
                        step: 5,
                        onEditingChanged: { editing in
                            isEditing = editing
                            if !editing {
                                onSet("manual", Int(sliderValue.rounded()))
                            }
                        }
                    )
                    .disabled(!online)

                    Text("\(Int(sliderValue.rounded()))%")
                        .font(.caption.weight(.semibold))
                        .monospacedDigit()
                        .frame(width: 38, alignment: .trailing)
                }
            }
        }
        .padding(.vertical, 2)
        .onAppear {
            sliderValue = Double(fan.percent ?? 0)
        }
        .onChange(of: fan.percent) { _, next in
            if !isEditing, let next {
                sliderValue = Double(next)
            }
        }
    }
}

private struct AdaptiveProfileStatus: View {
    let power: PowerTelemetry
    let state: DeviceState?
    let connected: Bool

    private var online: Bool { connected && state?.deviceOnline == true }

    private var stage: String {
        guard online else { return "연결 대기" }
        guard state?.hasReport == true else { return "상태 확인 중" }
        guard state?.mode == .off else { return "REMOTE 모드 대기" }
        return power.profile == nil ? "단계 확인 중" : power.profileLabel
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            LabeledContent("현재 자동 단계") {
                Text(stage).bold().foregroundStyle(Color.accentColor)
            }
            if online, let load = power.cpuPercent, (0...100).contains(load) {
                let percent = (load / 100).formatted(.percent.precision(.fractionLength(0)))
                VStack(alignment: .leading, spacing: 5) {
                    LabeledContent("CPU 부하", value: percent)
                        .font(.subheadline).monospacedDigit()
                    ProgressView(value: load, total: 100)
                        .progressViewStyle(.linear)
                        .accessibilityHidden(true)
                }
            } else {
                LabeledContent("CPU 부하", value: online ? "측정값 없음" : "연결 대기")
                    .font(.subheadline).foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 4)
    }
}

private struct ActivityTitle: View {
    let entry: ActivityRecord

    var body: some View {
        HStack(spacing: 5) {
            if entry.failed {
                Image(systemName: "exclamationmark.circle")
                    .foregroundStyle(.orange).accessibilityLabel("확인 필요")
            }
            Text("\(entry.source.rawValue) · \(entry.command.mode.label)")
        }
        .font(.subheadline.weight(.semibold))
    }
}

struct ActivityHistoryView: View {
    @Environment(AwayModeStore.self) private var store

    var body: some View {
        List(store.records) { entry in
            VStack(alignment: .leading, spacing: 5) {
                ActivityTitle(entry: entry)
                Text(entry.displayMessage).font(.subheadline)
                Text(entry.date.formatted(date: .abbreviated, time: .standard))
                    .font(.caption).foregroundStyle(.secondary)
            }
            .padding(.vertical, 3)
        }
        .navigationTitle("전체 실행 기록")
    }
}

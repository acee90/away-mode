import SwiftUI

struct DashboardView: View {
    let device: PairingCredentials
    @Environment(AwayModeStore.self) private var store
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.openURL) private var openURL
    @State private var repairing = false
    @ScaledMetric(relativeTo: .title3) private var switchWidth: CGFloat = 110
    @ScaledMetric(relativeTo: .title3) private var switchHeight: CGFloat = 56
    @ScaledMetric(relativeTo: .title3) private var knobSize: CGFloat = 42

    private var connectionText: String {
        switch store.connection {
        case .idle, .connecting: return "PC에 연결 중…"
        case .retrying: return "다시 연결 중…"
        case .unauthorized: return "PC 다시 연결 필요"
        case .connected: return store.state?.deviceOnline == true ? "온라인" : "오프라인"
        }
    }
    private var online: Bool { store.connection == .connected && store.state?.deviceOnline == true }
    private var automationText: String {
        guard device.home.enabled else { return "꺼짐" }
        if store.geofences.isMonitoring(device.id) { return "켜짐 · 반경 \(Int(device.home.radius))m" }
        return store.geofences.canMonitor ? "영역 등록 확인 중" : "위치 권한 확인 필요"
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                statusCard
                if let power = store.state?.power {
                    powerTelemetryCard(power)
                }
                if let notice = store.notice {
                    noticeBanner(notice)
                }
                NavigationLink {
                    GeofenceSettingsView(device: device)
                } label: {
                    HStack(spacing: 12) {
                        Image(systemName: "house.and.flag").font(.title2).foregroundStyle(Color.teal)
                        VStack(alignment: .leading, spacing: 4) {
                            Text("자동화 설정").font(.headline)
                            Text(automationText).font(.subheadline).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Image(systemName: "chevron.right").font(.footnote.bold()).foregroundStyle(.secondary)
                    }
                    .padding().background(Color(uiColor: .secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 18))
                }
                .buttonStyle(.plain)
            }
            .frame(maxWidth: 580).padding().frame(maxWidth: .infinity)
        }
        .background(Color(uiColor: .systemGroupedBackground))
        .navigationTitle(device.name)
        .toolbar {
            if store.roster.devices.count > 1 {
                ToolbarItem(placement: .topBarLeading) {
                    Menu {
                        ForEach(store.roster.devices) { pc in
                            Button { store.select(pc.id) } label: {
                                if device.id == pc.id { Label(pc.name, systemImage: "checkmark") } else { Text(pc.name) }
                            }
                        }
                    } label: { Label("PC 선택", systemImage: "desktopcomputer") }
                }
            }
            ToolbarItem(placement: .topBarTrailing) {
                NavigationLink { SettingsView(device: device) } label: { Label("설정 및 로그", systemImage: "gearshape") }
            }
        }
        .sheet(isPresented: $repairing) { NavigationStack { PairingView() } }
    }

    private func powerTelemetryCard(_ power: PowerTelemetry) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Label("전력 · 온도", systemImage: "bolt.fill")
                    .font(.headline)
                    .foregroundStyle(.primary)
                Spacer()
                Text(power.profileMode == "adaptive" ? "\(power.profileLabel) · 자동" : power.profileLabel)
                    .font(.caption.weight(.semibold))
                    .padding(.horizontal, 10).padding(.vertical, 4)
                    .background(Color.accentColor.opacity(0.15), in: Capsule())
                    .foregroundStyle(Color.accentColor)
            }
            HStack(spacing: 12) {
                if let cpu = power.cpuPercent {
                    telemetryItem("CPU", String(format: "%.1f%%", cpu))
                }
                if let mem = power.memUsedPercent {
                    telemetryItem("RAM", String(format: "%.1f%%", mem))
                }
                if let cpuT = power.cpuTempC {
                    telemetryItem("CPU 온도", String(format: "%.1f°C", cpuT))
                }
                if let gpuT = power.gpuTempC {
                    telemetryItem("GPU 온도", String(format: "%.1f°C", gpuT))
                }
                if let gpuW = power.gpuPowerW {
                    telemetryItem("GPU 전력", String(format: "%.1fW", gpuW))
                }
            }
        }
        .padding()
        .background(Color(uiColor: .secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 18))
    }

    private func telemetryItem(_ title: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.caption2).foregroundStyle(.secondary)
            Text(value).font(.subheadline.weight(.semibold)).monospacedDigit()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func noticeBanner(_ notice: String) -> some View {
        let isSettingsNotice = notice.contains("iOS 설정")
        return HStack(alignment: .top, spacing: 10) {
            Image(systemName: isSettingsNotice ? "bell.badge" : "exclamationmark.triangle.fill")
                .foregroundStyle(isSettingsNotice ? .orange : .red)
            Text(notice).font(.callout).foregroundStyle(.primary)
            Spacer(minLength: 4)
            if isSettingsNotice {
                Button("설정 열기") {
                    if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
                }
                .font(.callout.weight(.semibold))
            }
            Button {
                store.notice = nil
            } label: {
                Image(systemName: "xmark").font(.caption.bold()).foregroundStyle(.secondary)
                    .frame(minWidth: 28, minHeight: 28)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("알림 닫기")
        }
        .padding(14)
        .background(Color(uiColor: .secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 14))
    }

    private var statusCard: some View {
        VStack(spacing: 0) {
            HStack {
                HStack(spacing: 6) {
                    Circle().frame(width: 8, height: 8).accessibilityHidden(true)
                    Text(connectionText).lineLimit(1).minimumScaleFactor(0.8)
                }
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(online ? MonitorStyle.accent : Color(white: 0.82))
                Spacer()
            }.frame(minHeight: 44)

            if let state = store.state, state.hasReport {
                ZStack {
                    Image("MonitorBody").resizable().scaledToFit()
                    Image("MonitorLight").resizable().scaledToFit().opacity(state.mode == .on ? 1 : 0)
                }
                .aspectRatio(240 / 132.0, contentMode: .fit).frame(maxWidth: 174)
                .opacity(online ? 1 : 0.6)
                .animation(reduceMotion ? nil : .timingCurve(0.2, 0, 0, 1, duration: 0.3), value: state.mode)
                .accessibilityHidden(true)
                powerSwitch(state).padding(.top, 8)
                if store.pending != nil || !online {
                    Text(store.pending != nil ? "PC 응답 대기 중…" : "마지막으로 확인한 상태")
                        .font(.footnote).foregroundStyle(MonitorStyle.secondaryText).padding(.top, 4)
                }
            } else if store.connection == .unauthorized {
                VStack(spacing: 12) {
                    Text("PC 연결 인증이 만료되었습니다").font(.headline)
                    Button("다시 연결") { repairing = true }
                        .buttonStyle(.borderedProminent)
                        .tint(MonitorStyle.switchOn)
                        .foregroundStyle(MonitorStyle.ink)
                }
                .padding(.vertical, 20)
            } else {
                Text("모니터 상태 확인 중").font(.headline).padding(.vertical, 24)
            }
            Divider().overlay(.white.opacity(0.25)).padding(.top, 16)
            SavingsTicker(state: store.state, online: online)
        }
        .foregroundStyle(.white)
        .frame(maxWidth: .infinity)
        .padding(.horizontal, 20).padding(.top, 10)
        .background(MonitorStyle.card, in: RoundedRectangle(cornerRadius: 22))
    }

    private func powerSwitch(_ state: DeviceState) -> some View {
        let isOn = (store.pending?.mode ?? state.mode) == .on
        let binding = Binding(get: { isOn }, set: { store.send($0 ? .turnMonitorOn : .turnMonitorOff) })
        return Button { binding.wrappedValue.toggle() } label: {
            HStack(spacing: 12) {
                Text("모니터").font(.title3.weight(.semibold))
                Spacer(minLength: 0)
                ZStack {
                    Text(verbatim: isOn ? "ON" : "OFF")
                        .font(.system(.title3, design: .rounded, weight: .bold))
                        .lineLimit(1).minimumScaleFactor(0.7)
                        .padding(isOn ? .trailing : .leading, knobSize + 4)
                        .foregroundStyle(isOn ? MonitorStyle.ink : .white)
                    Circle().fill(.white).frame(width: knobSize, height: knobSize)
                        .frame(maxWidth: .infinity, alignment: isOn ? .trailing : .leading)
                        .padding(.horizontal, 7)
                }
                .frame(width: switchWidth).frame(minHeight: switchHeight)
                .background(isOn ? MonitorStyle.switchOn : MonitorStyle.switchOff, in: Capsule())
                .overlay { Capsule().strokeBorder(.white.opacity(isOn ? 0 : 0.32)) }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(PressScaleButtonStyle())
        .animation(reduceMotion ? nil : .easeInOut(duration: 0.22), value: isOn)
        .accessibilityRepresentation { Toggle("\(device.name) 모니터 전원", isOn: binding) }
        .disabled(!store.canControl)
    }

}

private struct SavingsTicker: View {
    let state: DeviceState?
    let online: Bool
    @State private var index = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.accessibilityVoiceOverEnabled) private var voiceOver
    @Environment(\.scenePhase) private var scenePhase
    private var rotates: Bool { (state?.usage != nil || (online && state?.mode == .off)) && !reduceMotion && !voiceOver && scenePhase == .active }

    var body: some View {
        TimelineView(.everyMinute) { tick in
            let session = state?.offSession(at: tick.date)
            let today = state?.usage?.summary(.day, at: tick.date, live: online).savings
            let active = session ?? today
            let label = session != nil ? "꺼진 지" : "오늘 누적"
            let running = session != nil || (online && state?.usage?.activeSince != nil)
            let values = active.map { [$0.energyText, "약 " + $0.costText] }
            NavigationLink { UsageView() } label: {
                ViewThatFits(in: .horizontal) {
                    tickerRow(label: label, active: active, asOf: tick.date, running: running, values: values)
                    HStack(spacing: 8) {
                        Image(systemName: "chart.bar.fill").foregroundStyle(MonitorStyle.accent)
                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 6) {
                                Text(label).foregroundStyle(MonitorStyle.secondaryText)
                                if let active {
                                    SavingsClock(savings: active, asOf: tick.date, running: running)
                                        .fontWeight(.semibold).monospacedDigit()
                                }
                            }
                            Text(values?[index] ?? "기록 대기 중").fontWeight(.semibold).monospacedDigit()
                        }
                        Spacer(minLength: 1)
                        Image(systemName: "chevron.right").foregroundStyle(MonitorStyle.secondaryText)
                    }
                }
                .font(.caption)
                .padding(.vertical, 6)
                .frame(minHeight: 46).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("절약 기록 보기")
            .accessibilityValue(active.map { [label, $0.durationText, $0.energyText, $0.costText].joined(separator: ", ") } ?? "기록 대기 중")
        }
        .task(id: rotates) {
            index = 0
            guard rotates else { return }
            do {
                while !Task.isCancelled {
                    try await Task.sleep(for: .seconds(4))
                    withAnimation(.easeInOut(duration: 0.3)) { index = (index + 1) % 2 }
                }
            } catch { return }
        }
    }

    private func tickerRow(label: String, active: MonitorOffSession?, asOf: Date, running: Bool, values: [String]?) -> some View {
        HStack(spacing: 8) {
            Image(systemName: "chart.bar.fill").foregroundStyle(MonitorStyle.accent)
            Text(label).foregroundStyle(MonitorStyle.secondaryText)
            if let active {
                SavingsClock(savings: active, asOf: asOf, running: running)
                    .fontWeight(.semibold).monospacedDigit()
                Text("·")
            }
            ZStack(alignment: .leading) {
                Text(values?[index] ?? "기록 대기 중").fontWeight(.semibold).monospacedDigit()
                    .id(index).transition(.push(from: .bottom))
            }.clipped()
            Spacer(minLength: 1)
            Image(systemName: "chevron.right").foregroundStyle(MonitorStyle.secondaryText)
        }
        .lineLimit(1)
    }
}

#if DEBUG
#Preview("모니터 OFF") {
    let store = AwayModeStore.preview(.off)
    NavigationStack { DashboardView(device: store.selected!) }.environment(store)
}

#Preview("모니터 ON") {
    let store = AwayModeStore.preview(.on)
    NavigationStack { DashboardView(device: store.selected!) }.environment(store)
}
#endif

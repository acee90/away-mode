import SwiftUI

enum DashboardRoute: Hashable { case settings, usage, activity }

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
        case .connected:
            if store.pending != nil { return "PC 응답 대기 중…" }
            if !online { return reportedMode == nil ? "오프라인" : "오프라인 · 마지막 확인 상태" }
            return reportedMode == nil ? "모니터 상태 확인 중" : "온라인"
        }
    }
    private var online: Bool { store.connection == .connected && store.state?.deviceOnline == true }
    private var reportedMode: MonitorPower? {
        guard let state = store.state, state.hasReport else { return nil }
        return state.mode
    }
    private var automationText: String {
        guard device.home.enabled else { return "꺼짐" }
        if store.geofences.isMonitoring(device.id) { return "켜짐 · 반경 \(Int(device.home.radius))m" }
        return store.geofences.canMonitor ? "영역 등록 확인 중" : "위치 권한 확인 필요"
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                statusCard
                NavigationLink(value: DashboardRoute.settings) {
                    HStack(spacing: 12) {
                        Image(systemName: "slider.horizontal.3").font(.title2).foregroundStyle(Color.accentColor)
                        VStack(alignment: .leading, spacing: 4) {
                            Text("세부 설정 · 전력 상세 · 자동화").font(.headline)
                            Text(advancedSummaryText).font(.subheadline).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Image(systemName: "chevron.right").font(.footnote.bold()).foregroundStyle(.secondary)
                    }
                    .padding().background(Color(uiColor: .secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 18))
                }
                .buttonStyle(.plain)
                if let notice = store.notice {
                    noticeBanner(notice)
                }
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
                NavigationLink(value: DashboardRoute.settings) { Label("세부 설정", systemImage: "gearshape") }
            }
        }
        .navigationDestination(for: DashboardRoute.self) { route in
            switch route {
            case .settings: SettingsView(device: device)
            case .usage: UsageView()
            case .activity: ActivityHistoryView()
            }
        }
        .sheet(isPresented: $repairing) { NavigationStack { PairingView() } }
    }

    private var advancedSummaryText: String {
        var parts: [String] = []
        if let w = store.state?.power?.totalPowerW ?? store.state?.power?.gpuPowerW {
            parts.append(String(format: "본체 %.1fW", w))
        }
        if let prof = store.state?.power?.profileLabel {
            parts.append(prof)
        }
        parts.append("자동화 " + automationText)
        return parts.joined(separator: " · ")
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

            ZStack {
                Image("MonitorBody").resizable().scaledToFit()
                Image("MonitorLight").resizable().scaledToFit().opacity(reportedMode == .on ? 1 : 0)
            }
            .aspectRatio(240 / 132.0, contentMode: .fit).frame(maxWidth: 174)
            .opacity(reportedMode == nil ? 0.35 : online ? 1 : 0.6)
            .animation(reduceMotion || reportedMode == nil ? nil : .easeOut(duration: 0.22), value: reportedMode)
            .accessibilityHidden(true)
            powerControl.padding(.top, 8)
            Divider().overlay(.white.opacity(0.25)).padding(.top, 16)
            SavingsTicker(state: store.state, online: online)
        }
        .foregroundStyle(.white)
        .frame(maxWidth: .infinity)
        .padding(.horizontal, 20).padding(.top, 10)
        .background(MonitorStyle.card, in: RoundedRectangle(cornerRadius: 22))
    }

    @ViewBuilder private var powerControl: some View {
        if store.connection == .unauthorized {
            Button { repairing = true } label: {
                powerRow(detail: "인증 필요") { Text("다시 연결").font(.headline).foregroundStyle(MonitorStyle.accent) }
            }
            .buttonStyle(.plain)
        } else if let mode = reportedMode {
            powerSwitch(mode)
        } else {
            powerRow(detail: "상태 확인 중") {
                Image(systemName: "ellipsis")
                    .foregroundStyle(MonitorStyle.secondaryText)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(MonitorStyle.switchOff, in: Capsule())
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("모니터 전원 상태 미확인")
        }
    }

    private func powerRow<Control: View>(detail: String, @ViewBuilder control: () -> Control) -> some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text("REMOTE 모드").font(.title3.weight(.semibold))
                Text(detail).font(.caption).foregroundStyle(MonitorStyle.secondaryText)
            }
            Spacer(minLength: 0)
            control().frame(width: switchWidth, height: switchHeight)
        }
        .contentShape(Rectangle())
    }

    private func powerSwitch(_ mode: MonitorPower) -> some View {
        let isRemote = (store.pending?.mode ?? mode) == .off
        let binding = Binding(get: { isRemote }, set: { store.send($0 ? .turnMonitorOff : .turnMonitorOn) })
        return Button { binding.wrappedValue.toggle() } label: {
            powerRow(detail: isRemote ? "모니터 꺼짐" : "모니터 켜짐") {
                ZStack {
                    Text(verbatim: isRemote ? "ON" : "OFF")
                        .font(.system(.title3, design: .rounded, weight: .bold))
                        .lineLimit(1).minimumScaleFactor(0.7)
                        .padding(isRemote ? .trailing : .leading, knobSize + 4)
                        .foregroundStyle(isRemote ? MonitorStyle.ink : .white)
                    Circle().fill(.white).frame(width: knobSize, height: knobSize)
                        .frame(maxWidth: .infinity, alignment: isRemote ? .trailing : .leading)
                        .padding(.horizontal, 7)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(isRemote ? MonitorStyle.switchOn : MonitorStyle.switchOff, in: Capsule())
                .overlay { Capsule().strokeBorder(.white.opacity(isRemote ? 0 : 0.32)) }
            }
        }
        .buttonStyle(PressScaleButtonStyle())
        .animation(reduceMotion ? nil : .easeInOut(duration: 0.22), value: isRemote)
        .accessibilityRepresentation { Toggle("\(device.name) REMOTE 모드", isOn: binding) }
        .disabled(!store.canControl)
    }

}

private struct SavingsTicker: View {
    let state: DeviceState?
    let online: Bool
    @State private var showCost = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.accessibilityVoiceOverEnabled) private var voiceOver
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        TimelineView(.everyMinute) { tick in
            let session = online ? state?.offSession(at: tick.date) : nil
            let today = state?.usage?.summary(.day, at: tick.date, live: online).savings
            let active = session ?? today
            let label = session != nil ? "REMOTE 유지" : "오늘 누적"
            let running = session != nil || (online && state?.usage?.activeSince != nil)
            let stats = state?.power?.stats
            let wh = stats?.history?.today?.savedWh ?? stats?.savedWh
            let won = stats?.history?.today?.savedWon ?? stats?.savedWon
            let energy = wh.map { "오늘 " + $0.formatted(.number.precision(.fractionLength(0...1))) + " Wh" }
                ?? active?.energyText
            let cost = won.map { "오늘 약 " + $0.formatted(.number.precision(.fractionLength(0))) + "원" }
                ?? (wh == nil ? active.map { "약 " + $0.costText } : nil)
            let rotates = energy != nil && cost != nil && !reduceMotion && !voiceOver && scenePhase == .active
            let layout = typeSize >= .xxxLarge
                ? AnyLayout(VStackLayout(alignment: .leading, spacing: 2))
                : AnyLayout(HStackLayout(spacing: 8))
            NavigationLink(value: DashboardRoute.usage) {
                HStack(spacing: 8) {
                    Image(systemName: "chart.bar.fill").foregroundStyle(MonitorStyle.accent)
                    layout {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(label).foregroundStyle(MonitorStyle.secondaryText)
                            Group {
                                if let active {
                                    SavingsClock(savings: active, asOf: tick.date, running: running)
                                } else {
                                    Text(verbatim: "--:--:--")
                                }
                            }.fontWeight(.semibold).monospacedDigit()
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        ZStack(alignment: .trailing) {
                            Text((showCost ? cost : energy) ?? energy ?? cost ?? "기록 대기 중")
                                .fontWeight(.semibold).monospacedDigit()
                                .id(showCost).transition(.push(from: .bottom))
                        }.clipped()
                    }
                    Image(systemName: "chevron.forward").foregroundStyle(MonitorStyle.secondaryText)
                }
                .lineLimit(1).minimumScaleFactor(0.8)
                .font(.caption)
                .padding(.vertical, 6)
                .frame(minHeight: 46).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("절약 기록 보기")
            .accessibilityValue([active.map { label + " " + $0.durationText }, energy, cost]
                .compactMap { $0 }.joined(separator: ", "))
            .task(id: rotates) {
                showCost = false
                guard rotates else { return }
                do {
                    while !Task.isCancelled {
                        try await Task.sleep(for: .seconds(4))
                        withAnimation(.easeInOut(duration: 0.3)) { showCost.toggle() }
                    }
                } catch { return }
            }
        }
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

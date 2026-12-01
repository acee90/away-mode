import SwiftUI

struct DashboardView: View {
    let device: PairingCredentials
    @Environment(AwayModeStore.self) private var store
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var connectionText: String {
        switch store.connection {
        case .idle, .connecting: return "PC에 연결 중…"
        case .retrying: return "다시 연결 중…"
        case .unauthorized: return "PC 다시 연결 필요"
        case .connected: return store.state?.deviceOnline == true ? "PC 온라인" : "PC 오프라인"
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
                if let notice = store.notice { Text(notice).font(.callout).foregroundStyle(.red) }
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
            } else {
                Text("모니터 상태 확인 중").font(.headline).padding(.vertical, 24)
            }
            Divider().overlay(.white.opacity(0.25)).padding(.top, 16)
            SavingsTicker(usage: store.state?.usage, online: online)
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
                        .padding(isOn ? .trailing : .leading, 46)
                        .foregroundStyle(isOn ? MonitorStyle.ink : .white)
                    Circle().fill(.white).frame(width: 42, height: 42)
                        .frame(maxWidth: .infinity, alignment: isOn ? .trailing : .leading)
                        .padding(.horizontal, 7)
                }
                .frame(width: 110).frame(minHeight: 56)
                .background(isOn ? MonitorStyle.switchOn : MonitorStyle.switchOff, in: Capsule())
                .overlay { Capsule().strokeBorder(.white.opacity(isOn ? 0 : 0.32)) }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .animation(reduceMotion ? nil : .easeInOut(duration: 0.22), value: isOn)
        .accessibilityRepresentation { Toggle("\(device.name) 모니터 전원", isOn: binding) }
        .disabled(!store.canControl)
    }

}

private struct SavingsTicker: View {
    let usage: MonitorUsage?
    let online: Bool
    @State private var index = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.accessibilityVoiceOverEnabled) private var voiceOver
    @Environment(\.scenePhase) private var scenePhase
    private var rotates: Bool { usage != nil && !reduceMotion && !voiceOver && scenePhase == .active }

    var body: some View {
        TimelineView(.everyMinute) { tick in
            let today = usage?.summary(.day, at: tick.date, live: online).savings
            let values = today.map { [$0.energyText, "약 " + $0.costText] }
            NavigationLink { UsageView() } label: {
                HStack(spacing: 8) {
                    Image(systemName: "chart.bar.fill").foregroundStyle(MonitorStyle.accent)
                    Text("오늘 절감").foregroundStyle(MonitorStyle.secondaryText)
                    if let today {
                        SavingsClock(savings: today, asOf: tick.date, running: online && usage?.activeSince != nil)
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
                .font(.caption).lineLimit(1).minimumScaleFactor(0.75)
                .frame(minHeight: 46).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("절감 통계 보기")
            .accessibilityValue(today.map { [$0.durationText, $0.energyText, $0.costText].joined(separator: ", ") } ?? "기록 대기 중")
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

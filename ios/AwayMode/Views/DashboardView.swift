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
                if let notice = store.notice {
                    noticeBanner(notice)
                }
                NavigationLink {
                    SettingsView(device: device)
                } label: {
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
                NavigationLink { SettingsView(device: device) } label: { Label("세부 설정", systemImage: "gearshape") }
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
            HomeStatsStrip(state: store.state, online: online)
        }
        .foregroundStyle(.white)
        .frame(maxWidth: .infinity)
        .padding(.horizontal, 20).padding(.top, 10)
        .background(MonitorStyle.card, in: RoundedRectangle(cornerRadius: 22))
    }

    private func powerSwitch(_ state: DeviceState) -> some View {
        let isRemote = (store.pending?.mode ?? state.mode) == .off
        let binding = Binding(get: { isRemote }, set: { store.send($0 ? .turnMonitorOff : .turnMonitorOn) })
        return Button { binding.wrappedValue.toggle() } label: {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("REMOTE 모드").font(.title3.weight(.semibold))
                    Text(isRemote ? "모니터 꺼짐" : "모니터 켜짐")
                        .font(.caption)
                        .foregroundStyle(MonitorStyle.secondaryText)
                }
                Spacer(minLength: 0)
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
                .frame(width: switchWidth).frame(minHeight: switchHeight)
                .background(isRemote ? MonitorStyle.switchOn : MonitorStyle.switchOff, in: Capsule())
                .overlay { Capsule().strokeBorder(.white.opacity(isRemote ? 0 : 0.32)) }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(PressScaleButtonStyle())
        .animation(reduceMotion ? nil : .easeInOut(duration: 0.22), value: isRemote)
        .accessibilityRepresentation { Toggle("\(device.name) REMOTE 모드", isOn: binding) }
        .disabled(!store.canControl)
    }

}

private struct HomeStatsStrip: View {
    let state: DeviceState?
    let online: Bool

    var body: some View {
        TimelineView(.everyMinute) { tick in
            let session = state?.offSession(at: tick.date)
            let today = state?.usage?.summary(.day, at: tick.date, live: online).savings
            let active = session ?? today
            let running = session != nil || (online && state?.usage?.activeSince != nil)
            let monitorText: String = {
                guard let state, state.hasReport else { return "--" }
                return state.mode == .off ? "꺼짐" : "켜짐"
            }()
            let savingsText: String = {
                if let saved = state?.power?.stats?.savedWh, saved > 0 {
                    return "\(Int(saved.rounded())) Wh"
                }
                return active?.energyText ?? "0 Wh"
            }()

            NavigationLink { UsageView() } label: {
                HStack(spacing: 8) {
                    VStack(spacing: 2) {
                        Text("유지시간").font(.caption2).foregroundStyle(MonitorStyle.secondaryText)
                        if let active {
                            SavingsClock(savings: active, asOf: tick.date, running: running)
                                .font(.caption.weight(.semibold)).monospacedDigit()
                        } else {
                            Text("0분").font(.caption.weight(.semibold))
                        }
                    }
                    .frame(maxWidth: .infinity)

                    VStack(spacing: 2) {
                        Text("절약 예상").font(.caption2).foregroundStyle(MonitorStyle.secondaryText)
                        Text(savingsText).font(.caption.weight(.semibold)).monospacedDigit()
                    }
                    .frame(maxWidth: .infinity)

                    VStack(spacing: 2) {
                        Text("모니터").font(.caption2).foregroundStyle(MonitorStyle.secondaryText)
                        Text(monitorText).font(.caption.weight(.semibold))
                    }
                    .frame(maxWidth: .infinity)
                }
                .padding(.vertical, 8)
                .frame(minHeight: 48)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("절약 기록 보기")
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

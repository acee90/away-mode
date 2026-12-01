import SwiftUI

struct DashboardView: View {
    let device: PairingCredentials
    @Environment(AwayModeStore.self) private var store

    private var connectionText: String {
        switch store.connection {
        case .idle, .connecting: return "릴레이 연결 중…"
        case .retrying: return "릴레이 재연결 중…"
        case .unauthorized: return "다시 페어링 필요"
        case .connected: return store.state?.deviceOnline == true ? "PC 온라인" : "PC 오프라인 · 연결 대기 중"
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
            VStack(alignment: .leading, spacing: 24) {
                VStack(alignment: .leading, spacing: 14) {
                    HStack {
                        Label(connectionText, systemImage: "circle.fill")
                            .font(.subheadline.weight(.semibold))
                        Spacer()
                        Image(systemName: "desktopcomputer").font(.title2)
                    }
                    .foregroundStyle(online ? Color.mint : Color(white: 0.82))
                    VStack(alignment: .leading, spacing: 6) {
                        if !online && store.state != nil { Text("마지막으로 받은 모드").font(.caption) }
                        Text(store.state?.mode.rawValue ?? "상태 대기 중")
                            .font(.system(.largeTitle, design: .rounded, weight: .bold))
                            .foregroundStyle(store.state?.mode == .normal ? Color.mint : Color.cyan)
                        if let mode = store.state?.mode {
                            Text(mode == .remote ? "가상 모니터 사용 · 물리 모니터 꺼짐" : "물리 모니터 사용 · 기본 절전 정책")
                                .font(.subheadline)
                        }
                    }
                    if let state = store.state {
                        Divider().overlay(.white.opacity(0.25))
                        LabeledContent("마지막 변경", value: state.changedDate?.formatted(date: .abbreviated, time: .shortened) ?? "기록 없음")
                        LabeledContent("전환 사유", value: state.lastReason)
                    }
                }
                .font(.footnote)
                .padding(22)
                .foregroundStyle(.white)
                .background(Color(red: 0.065, green: 0.11, blue: 0.18), in: RoundedRectangle(cornerRadius: 22))

                VStack(spacing: 10) {
                    commandButton(.on, title: "REMOTE 켜기", detail: "모니터 OFF", icon: "moon.fill")
                    commandButton(.off, title: "NORMAL 복귀", detail: "모니터 ON", icon: "sun.max.fill")
                    if let pending = store.pending { ProgressView("\(pending.mode.rawValue) 응답 대기 중…").font(.caption) }
                    if let notice = store.notice { Text(notice).font(.callout).foregroundStyle(.red) }
                }
                NavigationLink {
                    GeofenceSettingsView(device: device)
                } label: {
                    HStack(spacing: 12) {
                        Image(systemName: "house.and.flag").font(.title2).foregroundStyle(.teal)
                        VStack(alignment: .leading, spacing: 4) {
                            Text("집 위치 자동화").font(.headline)
                            Text(automationText).font(.subheadline).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Image(systemName: "chevron.right").font(.footnote.bold()).foregroundStyle(.secondary)
                    }
                    .padding().background(.regularMaterial, in: RoundedRectangle(cornerRadius: 15))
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

    private func commandButton(_ command: PCCommand, title: String, detail: String, icon: String) -> some View {
        Button { store.send(command) } label: {
            HStack {
                Label(title, systemImage: icon).font(.headline)
                Spacer()
                Text(detail).font(.subheadline)
            }.padding(.vertical, 6)
        }
        .buttonStyle(.borderedProminent)
        .tint(command == .on ? .blue : .teal)
        .disabled(!store.canControl || store.state?.mode == command.mode)
    }
}

import SwiftUI

struct SettingsView: View {
    let device: PairingCredentials
    @Environment(AwayModeStore.self) private var store
    @State private var pairing = false
    @State private var renaming = false
    @State private var renameID: UUID?
    @State private var unpairing = false
    @State private var name = ""
    @State private var error: String?

    var body: some View {
        List {
            Section("등록된 PC") {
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
                ForEach(store.records) { entry in
                    VStack(alignment: .leading, spacing: 5) {
                        HStack {
                            Text("\(entry.source.rawValue) · \(entry.command.mode.label)").font(.headline)
                            Spacer()
                            if entry.failed { Image(systemName: "exclamationmark.circle").foregroundStyle(.orange).accessibilityLabel("확인 필요") }
                        }
                        Text(entry.displayMessage).font(.subheadline)
                        Text(entry.date.formatted(date: .abbreviated, time: .standard))
                            .font(.caption).foregroundStyle(.secondary)
                    }.padding(.vertical, 3)
                }
            }
        }
        .navigationTitle("설정 및 로그")
        .onAppear { store.refreshLog() }
        .sheet(isPresented: $pairing) { NavigationStack { PairingView() } }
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
}

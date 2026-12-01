import SwiftUI

struct SettingsView: View {
    let device: PairingCredentials
    @Environment(AwayModeStore.self) private var store
    @State private var pairing = false
    @State private var renaming = false
    @State private var unpairing = false
    @State private var name = ""
    @State private var error: String?

    var body: some View {
        List {
            Section("등록된 PC") {
                ForEach(store.roster.devices) { pc in
                    Button { store.select(pc.id) } label: {
                        HStack {
                            Label(pc.name, systemImage: "desktopcomputer")
                            Spacer()
                            if pc.id == device.id { Image(systemName: "checkmark").accessibilityLabel("선택됨") }
                        }
                    }
                }
                Button { pairing = true } label: { Label("PC 추가", systemImage: "plus") }
            }
            Section("선택한 PC") {
                Button { name = store.selected?.name ?? device.name; renaming = true } label: {
                    LabeledContent("별칭", value: store.selected?.name ?? device.name)
                }
                LabeledContent("Device ID", value: device.deviceId).textSelection(.enabled)
                LabeledContent("릴레이", value: device.relay.absoluteString).textSelection(.enabled)
                Button("기기 연결 해제", role: .destructive) { unpairing = true }
                if let error { Text(error).foregroundStyle(.red) }
            }
            Section("최근 실행 기록") {
                if store.records.isEmpty {
                    Text("아직 이 PC의 전환 기록이 없습니다.").foregroundStyle(.secondary)
                }
                ForEach(store.records) { entry in
                    VStack(alignment: .leading, spacing: 5) {
                        HStack {
                            Text("\(entry.source.rawValue) · \(entry.command.mode.rawValue)").font(.headline)
                            Spacer()
                            if entry.failed { Image(systemName: "exclamationmark.circle").foregroundStyle(.orange).accessibilityLabel("확인 필요") }
                        }
                        Text(entry.message).font(.subheadline)
                        Text(entry.date.formatted(date: .abbreviated, time: .standard))
                            .font(.caption).foregroundStyle(.secondary)
                    }.padding(.vertical, 3)
                }
            }
        }
        .navigationTitle("설정 및 로그")
        .onAppear { store.refreshLog() }
        .sheet(isPresented: $pairing) { NavigationStack { PairingView() } }
        .alert("PC 별칭", isPresented: $renaming) {
            TextField("별칭", text: $name)
            Button("취소", role: .cancel) {}
            Button("저장") {
                do { try store.rename(name, id: device.id) } catch { self.error = error.localizedDescription }
            }.disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
        .confirmationDialog("\(device.name) 연결을 해제할까요?", isPresented: $unpairing, titleVisibility: .visible) {
            Button("연결 해제", role: .destructive) {
                do { try store.unpair(device.id) } catch { self.error = error.localizedDescription }
            }
        } message: { Text("이 iPhone에서 해당 PC의 페어링 정보와 실행 기록을 지우고 위치 자동화를 해제합니다.") }
    }
}

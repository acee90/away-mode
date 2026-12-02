import SwiftUI

struct PairingView: View {
    @Environment(AwayModeStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var address = RelayAddress.defaultURL
    @State private var code = ""
    @State private var advanced = false
    @State private var scanning = false
    @State private var pairing = false
    @State private var error: String?
    @FocusState private var codeFocused: Bool

    var body: some View {
        Form {
            Section {
                Label("PC 연결", systemImage: "desktopcomputer")
                    .font(.title2.bold())
                    .padding(.vertical, 4)
                Text("PC의 트레이에서 ‘기기 연결’을 열거나 터미널에서 away-mode pair를 실행하세요.")
                    .font(.subheadline)
                Button { codeFocused = false; scanning = true } label: {
                    Label("QR 코드 스캔", systemImage: "qrcode.viewfinder")
                }
            }
            Section("페어링 코드") {
                TextField("482-910", text: $code)
                    .accessibilityLabel("6자리 페어링 코드")
                    .font(.title.monospacedDigit())
                    .keyboardType(.numberPad)
                    .textContentType(.oneTimeCode)
                    .focused($codeFocused)
                    .onChange(of: code) { _, value in
                        let digits = value.filter { $0.isASCII && $0.isNumber }.prefix(6)
                        let formatted = digits.count <= 3 ? String(digits) : "\(digits.prefix(3))-\(digits.dropFirst(3))"
                        if formatted != value { code = formatted }
                    }
                if let error { Text(error).font(.callout).foregroundStyle(.red).accessibilityLabel("오류. " + error) }
                Button {
                    codeFocused = false
                    pairing = true
                    error = nil
                    Task {
                        defer { pairing = false }
                        do {
                            try await store.pair(address: address, code: code)
                            dismiss()
                        } catch { self.error = error.localizedDescription }
                    }
                } label: {
                    HStack {
                        Text(pairing ? "연결 중…" : "PC 연결하기")
                        Spacer()
                        if pairing { ProgressView() } else { Image(systemName: "arrow.right") }
                    }
                }
                .disabled(pairing || (try? RelayAddress.pairingCode(code)) == nil)
            }
            Section {
                DisclosureGroup("릴레이 주소 직접 입력", isExpanded: $advanced) {
                    TextField("https://relay.example.com", text: $address)
                        .keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                }
            } footer: {
                if !advanced { Text("릴레이 · " + address) }
            }
        }
        .disabled(pairing)
        .interactiveDismissDisabled(pairing)
        .navigationTitle("PC 연결")
        .toolbar {
            if store.selected != nil {
                ToolbarItem(placement: .cancellationAction) { Button("닫기") { dismiss() }.disabled(pairing) }
            }
        }
        .sheet(isPresented: $scanning) {
            QRScannerView { value in
                scanning = false
                if let invite = try? RelayAddress.parseRoomLink(value) {
                    address = invite.relay.absoluteString
                    codeFocused = false
                    pairing = true
                    error = nil
                    Task {
                        defer { pairing = false }
                        do {
                            _ = try await store.importRoom(invite: invite)
                            dismiss()
                        } catch { self.error = error.localizedDescription }
                    }
                    return
                }
                do {
                    let qr = try RelayAddress.parseQR(value)
                    address = qr.relay.absoluteString
                    error = nil
                    if let pairToken = qr.pairToken {
                        codeFocused = false
                        pairing = true
                        Task {
                            defer { pairing = false }
                            do {
                                try await store.pair(address: qr.relay, token: pairToken)
                                dismiss()
                            } catch { self.error = error.localizedDescription }
                        }
                    } else {
                        codeFocused = true
                    }
                } catch { self.error = error.localizedDescription }
            }
        }
    }
}

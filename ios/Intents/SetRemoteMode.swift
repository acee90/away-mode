import AppIntents
import WidgetKit

@available(iOS 18.0, *)
struct SetRemoteMode: SetValueIntent {
    static var title: LocalizedStringResource = "PC 원격 모드 전환"
    static var isDiscoverable: Bool { false }
    @Parameter(title: "REMOTE 사용") var value: Bool
    @Parameter(title: "PC") var deviceID: String

    init() {}
    init(deviceID: String) { self.deviceID = deviceID }

    func perform() async throws -> some IntentResult {
        // Bind the tap to the PC that was displayed even if selection changed since rendering.
        guard let device = try KeychainStore().load().selected, device.id.uuidString == deviceID else { throw RelayError.noDevice }
        let command: PCCommand = value ? .on : .off
        let api = RelayHTTPClient()
        do {
            try await api.command(command, device: device)
        } catch {
            try? ActivityLog().append(ActivityRecord(source: .control, command: command, message: error.localizedDescription,
                                                     failed: true), device: device.id)
            throw error
        }
        let confirmed = await api.confirm(command, device: device)
        let message = confirmed ? "PC에서 \(command.mode.rawValue) 모드를 확인했습니다." : "릴레이에 전환 요청을 전달했습니다. PC 상태는 앱에서 확인하세요."
        try? ActivityLog().append(ActivityRecord(source: .control, command: command, message: message), device: device.id)
        WidgetCenter.shared.reloadTimelines(ofKind: SharedContainer.widgetKind)
        return .result()
    }
}

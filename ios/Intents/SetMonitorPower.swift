import AppIntents
import WidgetKit

@available(iOS 18.0, *)
struct SetMonitorPower: SetValueIntent {
    static var title: LocalizedStringResource = "PC 모니터 켜기 또는 끄기"
    static var isDiscoverable: Bool { false }
    @Parameter(title: "모니터 켜짐") var value: Bool
    @Parameter(title: "PC") var deviceID: String

    init() {}
    init(deviceID: String) { self.deviceID = deviceID }

    func perform() async throws -> some IntentResult {
        try await applyMonitorPower(value, deviceID: deviceID, source: .control)
        return .result()
    }
}

struct SetWidgetMonitorPower: AppIntent {
    static var title: LocalizedStringResource = "위젯에서 모니터 전원 변경"
    static var isDiscoverable: Bool { false }
    @Parameter(title: "PC") var deviceID: String
    @Parameter(title: "모니터 켜짐") var monitorOn: Bool

    init() {}
    init(deviceID: String, monitorOn: Bool) {
        self.deviceID = deviceID
        self.monitorOn = monitorOn
    }

    func perform() async throws -> some IntentResult {
        try await applyMonitorPower(monitorOn, deviceID: deviceID, source: .widget)
        return .result()
    }
}

private func applyMonitorPower(_ monitorOn: Bool, deviceID: String, source: CommandSource) async throws {
    defer {
        WidgetCenter.shared.reloadTimelines(ofKind: SharedContainer.widgetKind)
        if #available(iOS 18.0, *) { ControlCenter.shared.reloadControls(ofKind: SharedContainer.controlKind) }
    }
    // A tap on an old timeline must never switch a different PC.
    guard let device = try KeychainStore().load().selected, device.id.uuidString == deviceID else { throw RelayError.noDevice }
    let command: PCCommand = monitorOn ? .turnMonitorOn : .turnMonitorOff
    let api = RelayHTTPClient()
    do {
        try await api.command(command, device: device)
    } catch {
        try? ActivityLog().append(ActivityRecord(source: source, command: command, message: error.localizedDescription,
                                                 failed: true), device: device.id)
        throw error
    }
    let confirmed = await api.confirm(command, device: device)
    let message = confirmed ? "PC에서 \(command.mode.label) 상태를 확인했습니다." : "모니터 전환을 요청했습니다. PC 상태는 앱에서 확인하세요."
    try? ActivityLog().append(ActivityRecord(source: source, command: command, message: message), device: device.id)
}

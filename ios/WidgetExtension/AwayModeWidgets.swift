import SwiftUI
import WidgetKit

@main
struct AwayModeWidgets: WidgetBundle {
    var body: some Widget {
        PCStatusWidget()
        if #available(iOS 18.0, *) { RemoteControlWidget() }
    }
}

private struct StatusEntry: TimelineEntry {
    let date: Date
    let name: String
    let state: DeviceState?
    let message: String?
}

private struct StatusProvider: TimelineProvider {
    func placeholder(in context: Context) -> StatusEntry {
        StatusEntry(date: .now, name: "집 우분투",
                    state: DeviceState(deviceOnline: true, mode: .normal, lastReason: "relay", lastChangedAt: ""),
                    message: nil)
    }

    func getSnapshot(in context: Context, completion: @escaping (StatusEntry) -> Void) {
        if context.isPreview { completion(placeholder(in: context)) }
        else { Task { completion(await entry()) } }
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<StatusEntry>) -> Void) {
        Task {
            let current = await entry()
            completion(Timeline(entries: [current], policy: .after(.now.addingTimeInterval(15 * 60))))
        }
    }

    private func entry() async -> StatusEntry {
        var name = "Away Mode"
        do {
            guard let device = try KeychainStore().load().selected else { throw RelayError.noDevice }
            name = device.name
            let state = try await RelayHTTPClient().status(for: device)
            return StatusEntry(date: .now, name: name, state: state, message: nil)
        } catch {
            return StatusEntry(date: .now, name: name, state: nil, message:
                (error as? RelayError) == .noDevice ? "앱에서 PC를 연결하세요." : "상태를 확인할 수 없습니다.")
        }
    }
}

private struct PCStatusWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: SharedContainer.widgetKind, provider: StatusProvider()) { entry in
            VStack(alignment: .leading, spacing: 5) {
                Label(entry.name, systemImage: "desktopcomputer").font(.headline).lineLimit(1)
                Spacer()
                if let state = entry.state {
                    Text(state.mode.rawValue).font(.title.bold()).foregroundStyle(state.mode == .normal ? .green : .blue)
                    Text(state.deviceOnline ? "PC 온라인" : "오프라인 · 마지막 모드").font(.caption)
                } else { Text(entry.message ?? "").font(.callout) }
                HStack(spacing: 4) {
                    Text("확인")
                    Text(entry.date, style: .time)
                }.font(.caption2).foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .containerBackground(.background, for: .widget)
        }
        .configurationDisplayName("PC 상태")
        .description("Away Mode에서 선택한 PC의 연결 상태와 모드를 확인합니다.")
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}

@available(iOS 18.0, *)
private struct RemoteControlWidget: ControlWidget {
    struct Value {
        let deviceID: String
        let name: String
        let remote: Bool
    }

    struct Provider: ControlValueProvider {
        var previewValue: Value { Value(deviceID: "", name: "집 우분투", remote: false) }

        func currentValue() async throws -> Value {
            guard let device = try KeychainStore().load().selected else { throw RelayError.noDevice }
            let state = try await RelayHTTPClient().status(for: device)
            guard state.deviceOnline else { throw RelayError.offline }
            return Value(deviceID: device.id.uuidString, name: device.name, remote: state.mode == .remote)
        }
    }

    var body: some ControlWidgetConfiguration {
        StaticControlConfiguration(kind: SharedContainer.controlKind, provider: Provider()) { value in
            ControlWidgetToggle(isOn: value.remote, action: SetRemoteMode(deviceID: value.deviceID)) {
                Label(value.name, systemImage: "desktopcomputer")
            } valueLabel: { remote in
                Label(remote ? "REMOTE" : "NORMAL", systemImage: remote ? "moon.fill" : "sun.max.fill")
            }.tint(.cyan)
        }
        .displayName("PC 원격 모드")
        .description("선택한 우분투 PC의 REMOTE 모드를 전환합니다.")
    }
}

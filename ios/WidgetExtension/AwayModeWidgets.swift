import SwiftUI
import WidgetKit

@main
struct AwayModeWidgets: WidgetBundle {
    var body: some Widget {
        PCStatusWidget()
        if #available(iOS 18.0, *) { MonitorControlWidget() }
    }
}

private struct StatusEntry: TimelineEntry {
    var date: Date
    let name: String
    let state: DeviceState?
    let message: String?
    var deviceID: String? = nil
    var showsCost = false
}

private struct StatusProvider: TimelineProvider {
    func placeholder(in context: Context) -> StatusEntry {
        StatusEntry(date: .now, name: "집 우분투",
                    state: DeviceState(deviceOnline: true, mode: .on, lastReason: "relay", lastChangedAt: ""),
                    message: nil, deviceID: "preview")
    }

    func getSnapshot(in context: Context, completion: @escaping (StatusEntry) -> Void) {
        if context.isPreview { completion(placeholder(in: context)) }
        else { Task { completion(await entry()) } }
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<StatusEntry>) -> Void) {
        Task {
            let current = await entry()
            let refresh = current.date.addingTimeInterval(15 * 60)
            var dates = Set([current.date, current.date.addingTimeInterval(300), current.date.addingTimeInterval(600)])
            if let state = current.state, let session = state.offSession(at: current.date) {
                let today = state.usage?.summary(.day, at: current.date, live: true).savings.seconds ?? 0
                // Update the fixed clock prefix when minutes reach 10 or roll over to 00.
                for seconds in [session.seconds, today] {
                    let remainder = seconds.truncatingRemainder(dividingBy: 3600)
                    for boundary in [600.0, 3600.0, 4200.0] where boundary > remainder {
                        dates.insert(current.date.addingTimeInterval(boundary - remainder))
                    }
                }
            }
            if let midnight = Calendar.current.dateInterval(of: .day, for: current.date)?.end {
                dates.insert(midnight)
                dates.insert(midnight.addingTimeInterval(600))
            }
            let entries = dates.sorted().filter { $0 < refresh }.map { date in
                var next = current
                next.date = date
                next.showsCost = Int(date.timeIntervalSince(current.date) / 300) % 2 == 1
                return next
            }
            completion(Timeline(entries: entries, policy: .after(refresh)))
        }
    }

    private func entry() async -> StatusEntry {
        var name = "Away Mode"
        do {
            guard let device = try KeychainStore().load().selected else { throw RelayError.noDevice }
            name = device.name
            var state = try await RelayHTTPClient().status(for: device)
            if state.usage == nil {
                state.usage = MonitorUsage.observing(state, after: ObservedUsageStore.load(device.id), continuous: false, at: .now)
            }
            return StatusEntry(date: .now, name: name, state: state, message: nil, deviceID: device.id.uuidString)
        } catch {
            return StatusEntry(date: .now, name: name, state: nil, message:
                (error as? RelayError) == .noDevice ? "앱에서 PC를 연결하세요." : "상태를 확인할 수 없습니다.")
        }
    }
}

private struct PCStatusWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: SharedContainer.widgetKind, provider: StatusProvider()) { entry in
            StatusWidgetView(entry: entry)
        }
        .configurationDisplayName("PC 상태")
        .description("선택한 PC의 모니터 전원을 바꾸고 꺼둔 시간을 확인합니다.")
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}

private struct StatusWidgetView: View {
    let entry: StatusEntry
    @Environment(\.widgetFamily) private var family
    @Environment(\.showsWidgetContainerBackground) private var showsBackground

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 4) {
                Text(entry.name).font(.subheadline.weight(.medium)).lineLimit(1)
                Spacer(minLength: 1)
                if let state = entry.state, state.hasReport, let id = entry.deviceID {
                    Toggle("모니터 전원", isOn: state.mode == .on,
                           intent: SetWidgetMonitorPower(deviceID: id, monitorOn: state.mode == .off))
                        .labelsHidden().toggleStyle(.switch).tint(MonitorStyle.switchOn)
                        .accessibilityLabel("\(entry.name) 모니터 전원")
                        .disabled(!state.deviceOnline)
                }
            }
            Spacer(minLength: 1)
            if let state = entry.state, state.hasReport {
                Text(state.mode.label).font(.system(.title3, design: .rounded, weight: .bold))
                    .lineLimit(1).minimumScaleFactor(0.75)
                HStack(spacing: 4) {
                    if let session = state.offSession(at: entry.date) {
                        Text("꺼진 지 ") + clock(session, running: true)
                    } else { Text(state.deviceOnline ? "PC 온라인" : "오프라인 · 마지막 상태") }

                }
                .font(.caption).lineLimit(1).minimumScaleFactor(0.8)
            } else { Text(entry.message ?? "받은 상태가 없습니다.").font(.caption) }
            Spacer(minLength: 1)
            if family == .systemMedium, let usage = entry.state?.usage {
                Divider().overlay(showsBackground ? .white.opacity(0.25) : .clear)
                let today = usage.summary(.day, at: entry.date, live: entry.state?.deviceOnline == true).savings
                HStack(spacing: 6) {
                    Text("오늘 절감")
                    clock(today, running: entry.state?.deviceOnline == true && usage.activeSince != nil).fontWeight(.semibold)
                    Text(entry.showsCost ? "· 약 " + today.costText : "· " + today.energyText)
                }.font(.caption).monospacedDigit().lineLimit(1).minimumScaleFactor(0.75)
            }
        }
        .foregroundStyle(showsBackground ? Color.white : .primary)
        .containerBackground(for: .widget) { MonitorStyle.card }
    }

    private func clock(_ savings: MonitorOffSession, running: Bool) -> Text {
        guard running else { return Text(verbatim: savings.clockText) }
        let seconds = Int(savings.seconds)
        let remainder = savings.seconds.truncatingRemainder(dividingBy: 3600)
        let hourStart = entry.date.addingTimeInterval(-remainder)
        let prefix = String(format: "%02d:", seconds / 3600) + (remainder < 600 ? "0" : "")
        return Text(verbatim: prefix) + Text(timerInterval: hourStart...hourStart.addingTimeInterval(3600),
                                            countsDown: false, showsHours: false)
    }

}

@available(iOS 18.0, *)
private struct MonitorControlWidget: ControlWidget {
    struct Value {
        let deviceID: String
        let name: String
        let monitorOn: Bool
    }

    struct Provider: ControlValueProvider {
        var previewValue: Value { Value(deviceID: "", name: "집 우분투", monitorOn: true) }

        func currentValue() async throws -> Value {
            guard let device = try KeychainStore().load().selected else { throw RelayError.noDevice }
            let state = try await RelayHTTPClient().status(for: device)
            guard state.deviceOnline else { throw RelayError.offline }
            guard state.hasReport else { throw RelayError.invalidResponse }
            return Value(deviceID: device.id.uuidString, name: device.name, monitorOn: state.mode == .on)
        }
    }

    var body: some ControlWidgetConfiguration {
        StaticControlConfiguration(kind: SharedContainer.controlKind, provider: Provider()) { value in
            ControlWidgetToggle(isOn: value.monitorOn, action: SetMonitorPower(deviceID: value.deviceID)) {
                Label(value.name, systemImage: "desktopcomputer")
            } valueLabel: { monitorOn in
                Label(monitorOn ? MonitorPower.on.label : MonitorPower.off.label, systemImage: monitorOn ? "sun.max.fill" : "moon.fill")
            }.tint(.cyan)
        }
        .displayName("PC 모니터")
        .description("선택한 PC의 모니터를 켜거나 끕니다.")
    }
}

#if DEBUG
#Preview(as: .systemSmall) {
    PCStatusWidget()
} timeline: {
    StatusEntry(date: .now, name: "서재 PC", state: .preview(.off), message: nil, deviceID: "preview")
}

#Preview(as: .systemMedium) {
    PCStatusWidget()
} timeline: {
    StatusEntry(date: .now, name: "서재 PC", state: .preview(.on), message: nil, deviceID: "preview")
    StatusEntry(date: .now.addingTimeInterval(60), name: "서재 PC", state: .preview(.off), message: nil, deviceID: "preview")
}
#endif

import Foundation

enum UsagePeriod: String, CaseIterable {
    case day = "일간"
    case week = "주간"
}

struct UsageBucket: Identifiable {
    let interval: DateInterval
    let seconds: TimeInterval?
    var id: Date { interval.start }
}

struct UsageSummary {
    let interval: DateInterval
    let buckets: [UsageBucket]
    var savings: MonitorOffSession { MonitorOffSession(seconds: buckets.compactMap(\.seconds).reduce(0, +)) }
}

// Relay timestamps are Unix milliseconds. Each pair is a confirmed OFF interval for one PC.
struct MonitorUsage: Codable, Equatable {
    let since: Double
    let asOf: Double
    let periods: [[Double]]
    let activeSince: Double?
    var recordedOnPhone: Bool? = nil

    private func date(_ milliseconds: Double) -> Date { Date(timeIntervalSince1970: milliseconds / 1000) }
    var startDate: Date { date(since) }

    // Older relays only report the current mode. Save the spans this iPhone can confirm.
    static func observing(_ state: DeviceState, after previous: Self?, continuous: Bool, at now: Date) -> Self? {
        let time = now.timeIntervalSince1970 * 1000
        let cutoff = time - 8 * 86_400_000
        let reported = state.changedDate.flatMap { $0 <= now ? $0.timeIntervalSince1970 * 1000 : nil }
        let online = state.deviceOnline && state.hasReport
        guard previous != nil || online else { return nil }
        let active = online && state.mode == .off ? reported ?? (continuous ? previous?.activeSince : nil) ?? time : nil
        var spans = (previous?.periods ?? []).filter { $0.count == 2 && $0[1] > cutoff }
        if let previous, let start = previous.activeSince, start != active {
            var end = previous.asOf
            if continuous {
                if !state.deviceOnline { end = time }
                else if online && state.mode == .on { end = reported ?? time }
            }
            if end > start { spans.append([start, end]) }
        }
        if let active {
            // The PC can confirm an uninterrupted OFF session across a phone disconnect.
            spans = spans.compactMap { span in span[0] < active ? [span[0], min(span[1], active)] : nil }
        }
        return Self(since: max(cutoff, previous?.since ?? active ?? time), asOf: time,
                    periods: spans, activeSince: active, recordedOnPhone: true)
    }

    func stopping(at now: Date) -> Self {
        guard let start = activeSince else { return self }
        let end = now.timeIntervalSince1970 * 1000
        return Self(since: since, asOf: end, periods: periods + (end > start ? [[start, end]] : []),
                    activeSince: nil, recordedOnPhone: true)
    }

    func summary(_ period: UsagePeriod, at now: Date, live: Bool, calendar: Calendar = .current) -> UsageSummary {
        let today = calendar.startOfDay(for: now)
        let start = period == .day ? today : calendar.date(byAdding: .day, value: -6, to: today)!
        let end = calendar.date(byAdding: .day, value: 1, to: today)!
        let cutoff = live ? now : min(now, date(asOf))
        let component: Calendar.Component = period == .day ? .hour : .day

        var spans = periods
        if let activeSince { spans.append([activeSince, cutoff.timeIntervalSince1970 * 1000]) }
        // Union overlapping confirmations before splitting them at local hour/day boundaries.
        var intervals: [DateInterval] = []
        for span in spans.filter({ $0.count == 2 }).sorted(by: { $0[0] < $1[0] }) {
            let from = max(start, startDate, date(span[0]))
            let to = min(cutoff, date(span[1]))
            guard to > from else { continue }
            if let last = intervals.last, last.end >= from {
                intervals[intervals.count - 1] = DateInterval(start: last.start, end: max(last.end, to))
            } else {
                intervals.append(DateInterval(start: from, end: to))
            }
        }
        var buckets: [UsageBucket] = []
        var boundary = start
        while boundary < end, let next = calendar.date(byAdding: component, value: 1, to: boundary), next > boundary {
            let bucket = DateInterval(start: boundary, end: min(next, end))
            let recorded = bucket.end > startDate && bucket.start <= cutoff
            let seconds = recorded ? intervals.reduce(0) { $0 + ($1.intersection(with: bucket)?.duration ?? 0) } : nil
            buckets.append(UsageBucket(interval: bucket, seconds: seconds))
            boundary = next
        }
        return UsageSummary(interval: DateInterval(start: start, end: end), buckets: buckets)
    }
}

// The app writes the fallback; widgets only read it. Roster UUIDs isolate paired PCs and relays.
enum ObservedUsageStore {
    private static var defaults: UserDefaults? { SharedContainer.group.flatMap { UserDefaults(suiteName: $0) } }
    private static func key(_ id: UUID) -> String { "monitor.observed." + id.uuidString }

    static func load(_ id: UUID) -> MonitorUsage? {
        guard let data = defaults?.data(forKey: key(id)) else { return nil }
        return try? JSONDecoder().decode(MonitorUsage.self, from: data)
    }

    static func save(_ usage: MonitorUsage, for id: UUID) {
        if let data = try? JSONEncoder().encode(usage) { defaults?.set(data, forKey: key(id)) }
    }

    static func remove(_ id: UUID) { defaults?.removeObject(forKey: key(id)) }
}

#if DEBUG
extension DeviceState {
    static func preview(_ mode: MonitorPower, at now: Date = .now) -> Self {
        let calendar = Calendar.current
        let today = calendar.startOfDay(for: now)
        let offStart = now.addingTimeInterval(-132 * 60)
        let completed = (1...6).map { offset -> [Double] in
            let day = calendar.date(byAdding: .day, value: -offset, to: today)!
            let start = day.addingTimeInterval(8 * 3600).timeIntervalSince1970
            return [start * 1000, (start + Double(4 + offset % 4) * 3600) * 1000]
        }
        let usage = MonitorUsage(since: completed.last![0], asOf: now.timeIntervalSince1970 * 1000,
                                 periods: completed, activeSince: mode == .off ? offStart.timeIntervalSince1970 * 1000 : nil)
        return DeviceState(deviceOnline: true, mode: mode, lastReason: "relay", lastChangedAt: offStart.ISO8601Format(), usage: usage)
    }
}
#endif

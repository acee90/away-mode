import Charts
import SwiftUI

struct UsageView: View {
    @Environment(AwayModeStore.self) private var store
    @State private var period = UsagePeriod.day
    @State private var selection: Date?

    var body: some View {
        ScrollView {
            if let usage = store.state?.usage {
                TimelineView(.everyMinute) { tick in
                    let live = store.connection == .connected && store.state?.deviceOnline == true
                    let summary = usage.summary(period, at: tick.date, live: live)
                    VStack(alignment: .leading, spacing: 16) {
                        Picker("기간", selection: $period) {
                            ForEach(UsagePeriod.allCases, id: \.self) { Text($0.rawValue) }
                        }
                        .pickerStyle(.segmented)
                        .onChange(of: period) { _, _ in selection = nil }
                        if let first = summary.buckets.first {
                            Text(period == .day ? tick.date.formatted(.dateTime.month().day().weekday())
                                 : "\(first.id.formatted(.dateTime.month().day())) – \(tick.date.formatted(.dateTime.month().day()))")
                                .font(.subheadline).foregroundStyle(.secondary)
                        }
                        VStack(alignment: .leading, spacing: 12) {
                            Text("모니터를 끈 시간").font(.headline)
                            SavingsClock(savings: summary.savings, asOf: tick.date, running: live && usage.activeSince != nil)
                                .font(.system(.largeTitle, design: .rounded, weight: .bold)).monospacedDigit()
                            chart(summary)
                            if let selection, let bucket = summary.buckets.first(where: { $0.id <= selection && selection < $0.interval.end }) {
                                Text("\(bucketLabel(bucket)) · \(bucket.seconds.map { MonitorOffSession(seconds: $0).clockText } ?? "기록 없음")")
                                    .font(.caption).foregroundStyle(.secondary).monospacedDigit()
                            }
                        }.usageCard()
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 140), spacing: 10)], spacing: 10) {
                            VStack(alignment: .leading, spacing: 4) {
                                Text("예상 절감량").font(.subheadline).foregroundStyle(.secondary)
                                Text(summary.savings.energyText)
                                    .font(.system(.title2, design: .rounded, weight: .bold)).monospacedDigit()
                            }.usageCard()
                            VStack(alignment: .leading, spacing: 4) {
                                Text("예상 절감액").font(.subheadline).foregroundStyle(.secondary)
                                Text(summary.savings.costText)
                                    .font(.system(.title2, design: .rounded, weight: .bold)).monospacedDigit()
                            }.usageCard()
                        }
                        Text("모니터 1대 · \(MonitorOffSession.watts) W · 1 kWh당 \(MonitorOffSession.wonPerKWh)원 기준")
                            .font(.caption).foregroundStyle(.secondary)
                        Text(usage.recordedOnPhone == true
                             ? "이 iPhone에서 확인한 OFF 시간입니다. 릴레이를 업데이트하면 앱을 닫은 동안의 전환도 기록합니다."
                             : "\(usage.startDate.formatted(date: .abbreviated, time: .shortened))부터 릴레이에서 확인한 OFF 시간입니다.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
            } else {
                ContentUnavailableView("절감 기록 대기 중", systemImage: "chart.bar",
                                       description: Text("PC에서 상태를 보내면 기록을 시작합니다. 이전 버전의 릴레이를 사용 중이면 업데이트하세요."))
            }
        }
        .contentMargins(.horizontal, 18, for: .scrollContent)
        .background(Color(uiColor: .systemGroupedBackground))
        .navigationTitle("절약 기록")
    }

    private func bucketLabel(_ bucket: UsageBucket) -> String {
        period == .day ? bucket.id.formatted(.dateTime.hour()) : bucket.id.formatted(.dateTime.month().day().weekday())
    }

    private func chart(_ summary: UsageSummary) -> some View {
        let day = period == .day
        let unit: Calendar.Component = day ? .hour : .day
        return Chart(summary.buckets) { bucket in
            if let seconds = bucket.seconds {
                BarMark(x: .value("구간", bucket.id, unit: unit),
                        y: .value(day ? "분" : "시간", seconds / (day ? 60 : 3600)))
                    .foregroundStyle(.teal).cornerRadius(3)
                    .accessibilityLabel(bucketLabel(bucket))
                    .accessibilityValue(MonitorOffSession(seconds: seconds).durationText)
            }
        }
        .chartXScale(domain: summary.interval.start...summary.interval.end)
        .chartXAxis {
            AxisMarks(values: .stride(by: unit, count: day ? 6 : 1)) { value in
                if let date = value.as(Date.self) {
                    if date < summary.interval.end {
                        AxisValueLabel { Text(day ? date.formatted(.dateTime.hour(.twoDigits(amPM: .omitted))) : date.formatted(.dateTime.weekday(.narrow))) }
                    } else if day {
                        AxisValueLabel { Text("24") }
                    }
                }
            }
        }
        .chartYAxisLabel(day ? "분" : "시간")
        .chartXSelection(value: $selection)
        .frame(height: 155)
    }
}

#if DEBUG
#Preview("절감 통계") {
    NavigationStack { UsageView() }.environment(AwayModeStore.preview(.off))
}
#endif

private extension View {
    func usageCard() -> some View {
        frame(maxWidth: .infinity, alignment: .leading).padding(18)
            .background(Color(uiColor: .secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 18))
    }
}

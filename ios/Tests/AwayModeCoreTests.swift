import Foundation
import XCTest
@testable import AwayModeCore

final class AwayModeCoreTests: XCTestCase {
    private let relay = URL(string: "https://relay.example")!

    func testQRContainsOnlyAnHTTPSOrigin() throws {
        XCTAssertEqual(try RelayAddress.parse(" HTTPS://Relay.Example:443/ "), relay)
        XCTAssertEqual(try RelayAddress.parse("https://relay.example:8443/").port, 8443)
        for invalid in ["482-910", "http://relay.example", "https://user@relay.example",
                        "https://relay.example/?code=482-910", "https://relay.example/api", "https://relay.example/#482910"] {
            XCTAssertThrowsError(try RelayAddress.parse(invalid))
        }
        XCTAssertEqual(try RelayAddress.pairingCode("012345"), "012-345")
        XCTAssertEqual(try RelayAddress.pairingCode("482-910"), "482-910")
        for invalid in ["4829", "4829OO", "４８２９１０", "1234567"] {
            XCTAssertThrowsError(try RelayAddress.pairingCode(invalid))
        }
    }

    func testParseQRSupportsLegacyOriginAndOneTimePairToken() throws {
        let legacy = try RelayAddress.parseQR("https://relay.example/")
        XCTAssertEqual(legacy.relay, relay)
        XCTAssertNil(legacy.pairToken)

        let tokenized = try RelayAddress.parseQR("https://relay.example/pair#abcDEF_123456")
        XCTAssertEqual(tokenized.relay, relay)
        XCTAssertEqual(tokenized.pairToken, "abcDEF_123456")

        for invalid in ["https://relay.example/pair", "https://relay.example/pair#", "https://relay.example/room/123#tok", "http://relay.example/pair#tok"] {
            XCTAssertThrowsError(try RelayAddress.parseQR(invalid))
        }
    }

    func testDeviceStateDecodesPowerTelemetry() throws {
        let raw = #"{"deviceOnline":true,"mode":"REMOTE","lastReason":"display_woke_to_normal","lastChangedAt":"","power":{"profile":"power-saver","profile_mode":"adaptive","cpu_rapl_available":true,"cpu_percent":12.5,"mem_used_percent":40.0,"cpu_temp_c":42.1,"gpu_temp_c":39.0,"cpu_power_w":18.2,"gpu_power_w":3.0,"total_power_w":21.2,"fans":[{"id":"amdgpu:1","name":"GPU Fan","driver":"amdgpu","channel":1,"rpm":1250,"min_rpm":0,"max_rpm":3300,"percent":45,"mode":"manual","controllable":true,"writable":true}],"fan_failsafe_temp_c":85.0,"fan_failsafe_triggered":false,"stats":{"normal_avg_w":42.5,"remote_avg_w":21.0,"monitor_est_w":30.0,"delta_w":51.5,"delta_percent":71,"saved_wh":114.2,"saved_won":22.8,"history":{"today":{"saved_wh":114.2,"saved_won":22.8,"normal_avg_w":42.5,"remote_avg_w":21.0},"week":{"saved_wh":500.0,"saved_won":100.0},"month":{"saved_wh":1800.0,"saved_won":360.0},"quarter":{"saved_wh":4200.0,"saved_won":840.0}}}}}"#
        let state = try JSONDecoder().decode(DeviceState.self, from: Data(raw.utf8))
        XCTAssertEqual(state.changeSource, "물리 입력으로 복귀")
        XCTAssertEqual(state.power?.profileLabel, "절전")
        XCTAssertEqual(state.power?.cpuPercent, 12.5)
        XCTAssertEqual(state.power?.cpuPowerW, 18.2)
        XCTAssertEqual(state.power?.gpuPowerW, 3.0)
        XCTAssertEqual(state.power?.totalPowerW, 21.2)
        XCTAssertEqual(state.power?.fans?.count, 1)
        XCTAssertEqual(state.power?.fans?.first?.id, "amdgpu:1")
        XCTAssertEqual(state.power?.fans?.first?.rpm, 1250)
        XCTAssertEqual(state.power?.fans?.first?.percent, 45)
        XCTAssertEqual(state.power?.fans?.first?.modeLabel, "수동")
        XCTAssertEqual(state.power?.fanFailsafeTempC, 85.0)
        XCTAssertEqual(state.power?.stats?.deltaPercent, 71)
        XCTAssertEqual(state.power?.stats?.savedWh, 114.2)
        XCTAssertEqual(state.power?.stats?.history?.week?.savedWh, 500.0)
        XCTAssertEqual(state.power?.stats?.history?.month?.savedWh, 1800.0)
        XCTAssertEqual(state.power?.stats?.history?.quarter?.savedWh, 4200.0)
    }

    func testParseRoomLinkValidatesInviteFormat() throws {
        let invite = try RelayAddress.parseRoomLink("https://relay.example/room/a9f3bc12#roomTok_ABC")
        XCTAssertEqual(invite.relay, relay)
        XCTAssertEqual(invite.roomId, "a9f3bc12")
        XCTAssertEqual(invite.roomToken, "roomTok_ABC")

        for invalid in ["https://relay.example/room/a9f3bc12", "https://relay.example/room/#tok", "http://relay.example/room/abc#tok"] {
            XCTAssertThrowsError(try RelayAddress.parseRoomLink(invalid))
        }
    }

    func testReclaimPreservesSettingsAndRemovingOnePCPreservesTheOther() throws {
        var roster = PairedDevices()
        roster.pair(relay: relay, deviceId: "same", token: "first")
        let original = try XCTUnwrap(roster.selectedID)
        roster.devices[0].name = "작업실"
        roster.devices[0].home.onEntry = false
        roster.pair(relay: URL(string: "https://another.example")!, deviceId: "same", token: "second")
        let other = try XCTUnwrap(roster.selectedID)
        roster.pair(relay: relay, deviceId: "same", token: "replacement")
        XCTAssertEqual(roster.devices.count, 2)
        XCTAssertEqual(roster.selectedID, original)
        XCTAssertEqual(roster.selected?.name, "작업실")
        XCTAssertEqual(roster.selected?.clientToken, "replacement")
        XCTAssertEqual(roster.selected?.home.onEntry, false)
        XCTAssertEqual(try JSONDecoder().decode(PairedDevices.self, from: JSONEncoder().encode(roster)), roster)
        roster.remove(original)
        XCTAssertEqual(roster.selectedID, other)
        roster.remove(other)
        XCTAssertTrue(roster.devices.isEmpty)
        XCTAssertNil(roster.selected)
    }

    func testGeofenceDirectionsAndRadiusBounds() {
        var config = GeofenceConfig()
        XCTAssertEqual(config.radius, 150)
        config.enabled = true
        XCTAssertNil(config.command(for: .exit))
        config.center = HomePoint(latitude: 37.5, longitude: 127)
        XCTAssertEqual(config.command(for: .exit), .turnMonitorOff)
        XCTAssertEqual(config.command(for: .entry), .turnMonitorOn)
        config.onEntry = false
        XCTAssertNil(config.command(for: .entry))
        XCTAssertEqual(config.command(for: .exit), .turnMonitorOff)
        config.onEntry = true
        config.onExit = false
        XCTAssertNil(config.command(for: .exit))
        XCTAssertEqual(config.command(for: .entry), .turnMonitorOn)
        config.enabled = false
        XCTAssertNil(config.command(for: .entry))
        config.radius = 10
        XCTAssertEqual(config.boundedRadius, 100)
        config.radius = 1024
        XCTAssertEqual(config.boundedRadius, 500)
    }

    func testStateAcceptsDaemonAndWorkerTimestamps() {
        for stamp in ["2026-12-01T01:00:00.123456+00:00", "2026-12-01T01:00:00.123Z", "2026-12-01T01:00:00Z"] {
            XCTAssertNotNil(DeviceState(deviceOnline: false, mode: .on, lastReason: "relay", lastChangedAt: stamp).changedDate)
        }
        let initial = DeviceState(deviceOnline: false, mode: .on, lastReason: "unknown", lastChangedAt: "")
        XCTAssertNil(initial.changedDate)
        XCTAssertFalse(initial.hasReport)
        XCTAssertTrue(DeviceState(deviceOnline: true, mode: .on, lastReason: "relay", lastChangedAt: "").hasReport)
    }

    func testMonitorLabelsAndCommandsKeepTheirRelayValues() {
        XCTAssertEqual(MonitorPower(rawValue: "NORMAL")?.label, "모니터 ON")
        XCTAssertEqual(MonitorPower(rawValue: "REMOTE")?.label, "모니터 OFF")
        XCTAssertEqual(PCCommand.turnMonitorOn.rawValue, "off")
        XCTAssertEqual(PCCommand.turnMonitorOn.mode, .on)
        XCTAssertEqual(PCCommand.turnMonitorOff.rawValue, "on")
        XCTAssertEqual(PCCommand.turnMonitorOff.mode, .off)
        let previous = ActivityRecord(source: .departure, command: .turnMonitorOff,
                                      message: "외출 감지 · PC에서 REMOTE 모드를 확인했습니다.")
        XCTAssertEqual(previous.displayMessage, "외출 감지 · PC에서 모니터 OFF 상태를 확인했습니다.")
    }

    func testOffSessionUsesThePCTransitionAndStopsCountingStaleState() throws {
        let stamp = "2026-11-30T14:00:00.123456+00:00"
        let off = DeviceState(deviceOnline: true, mode: .off, lastReason: "relay", lastChangedAt: stamp)
        let start = try XCTUnwrap(off.changedDate)
        let dayLater = start.addingTimeInterval(24 * 3600)
        let session = try XCTUnwrap(off.offSession(at: dayLater))
        XCTAssertEqual(session.seconds, 86_400)
        XCTAssertEqual(session.kilowattHours, 0.72, accuracy: 0.000001)
        XCTAssertEqual(session.won, 144, accuracy: 0.000001)
        XCTAssertEqual(session.costText, "144원")
        XCTAssertEqual(off.offSession(at: start.addingTimeInterval(1))?.costText, "1원 미만")
        XCTAssertNil(off.offSession(at: start.addingTimeInterval(-1)))
        for state in [
            DeviceState(deviceOnline: false, mode: .off, lastReason: "relay", lastChangedAt: stamp),
            DeviceState(deviceOnline: true, mode: .on, lastReason: "relay", lastChangedAt: stamp),
            DeviceState(deviceOnline: true, mode: .off, lastReason: "unknown", lastChangedAt: "")
        ] {
            XCTAssertNil(state.offSession(at: dayLater))
        }
    }

    func testUsageSplitsAtLocalMidnightMergesOverlapsAndFreezesDisconnectedSessions() throws {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = try XCTUnwrap(TimeZone(identifier: "Asia/Seoul"))
        let midnight = try Date("2026-11-30T15:00:00Z", strategy: .iso8601)
        let ms = midnight.timeIntervalSince1970 * 1000
        let hour = 3_600_000.0
        let usage = MonitorUsage(since: ms - 3 * hour, asOf: ms + 2 * hour,
                                 periods: [[ms - hour, ms + hour], [ms, ms + hour]], activeSince: ms + hour)
        let now = midnight.addingTimeInterval(3.5 * 3600)
        let day = usage.summary(.day, at: now, live: true, calendar: calendar)
        XCTAssertEqual(day.buckets.count, 24)
        XCTAssertEqual(day.savings.seconds, 3.5 * 3600)
        XCTAssertEqual(day.buckets[3].seconds, 1800)
        XCTAssertNil(day.buckets[4].seconds)
        let week = usage.summary(.week, at: now, live: false, calendar: calendar)
        XCTAssertEqual(week.buckets.count, 7)
        XCTAssertNil(week.buckets[0].seconds)
        XCTAssertEqual(week.buckets[5].seconds, 3600)
        XCTAssertEqual(week.buckets[6].seconds, 7200)
        XCTAssertEqual(week.savings.won, 18, accuracy: 0.000001)
    }

    func testUsageCountsBothRepeatedHoursAtTheEndOfDaylightSaving() throws {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = try XCTUnwrap(TimeZone(identifier: "America/New_York"))
        let now = try Date("2026-11-01T18:00:00Z", strategy: .iso8601)
        let first = try Date("2026-11-01T05:00:00Z", strategy: .iso8601).timeIntervalSince1970 * 1000
        let usage = MonitorUsage(since: first, asOf: now.timeIntervalSince1970 * 1000,
                                 periods: [[first, first + 7_200_000]], activeSince: nil)
        let summary = usage.summary(.day, at: now, live: true, calendar: calendar)
        XCTAssertEqual(summary.buckets.count, 25)
        XCTAssertEqual(summary.buckets.compactMap(\.seconds).filter { $0 > 0 }, [3600, 3600])
        XCTAssertEqual(summary.savings.seconds, 7200)
    }

    func testLegacyRelayHistoryRecoversTheSameOffSessionWithoutCountingUnknownGaps() throws {
        let start = try Date("2026-12-01T02:00:00Z", strategy: .iso8601)
        let off = DeviceState(deviceOnline: true, mode: .off, lastReason: "relay", lastChangedAt: start.ISO8601Format())
        let first = try XCTUnwrap(MonitorUsage.observing(off, after: nil, continuous: false, at: start))
        let stopped = first.stopping(at: start.addingTimeInterval(600))
        let saved = try JSONDecoder().decode(MonitorUsage.self, from: JSONEncoder().encode(stopped))
        let resumed = try XCTUnwrap(MonitorUsage.observing(off, after: saved, continuous: false, at: start.addingTimeInterval(1200)))
        XCTAssertTrue(resumed.periods.isEmpty)
        let on = DeviceState(deviceOnline: true, mode: .on, lastReason: "relay", lastChangedAt: start.addingTimeInterval(1800).ISO8601Format())
        let finished = try XCTUnwrap(MonitorUsage.observing(on, after: resumed, continuous: true, at: start.addingTimeInterval(1810)))
        XCTAssertEqual(finished.periods.map { $0[1] - $0[0] }, [1_800_000])
        let afterGap = try XCTUnwrap(MonitorUsage.observing(on, after: stopped, continuous: false, at: start.addingTimeInterval(1810)))
        XCTAssertEqual(afterGap.periods.map { $0[1] - $0[0] }, [600_000])
    }

    func testWebSocketQueryRoundTripsOpaqueIdentityAndToken() throws {
        let device = PairingCredentials(id: UUID(), relay: relay, deviceId: "pc+1/2", clientToken: "a&b+c", name: "PC")
        let url = try RelayWebSocketClient.endpoint(for: device)
        XCTAssertEqual(url.scheme, "wss")
        XCTAssertEqual(url.path, "/ws/client")
        XCTAssertFalse(url.absoluteString.contains("+"))
        let items = try XCTUnwrap(URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems)
        XCTAssertEqual(items, [.init(name: "device_id", value: "pc+1/2"), .init(name: "token", value: "a&b+c")])
    }

    func testTransientNetworkRecoveryUsesThreeAndSevenSeconds() async throws {
        var calls = 0
        var waits: [Duration] = []
        try await RelayHTTPClient.retryTransient(sleep: { waits.append($0) }) {
            calls += 1
            if calls < 3 { throw URLError(.notConnectedToInternet) }
        }
        XCTAssertEqual(calls, 3)
        XCTAssertEqual(waits, [.seconds(3), .seconds(7)])
    }

    func testExhaustedRetriesAndCancellation() async {
        var calls = 0
        do {
            try await RelayHTTPClient.retryTransient(sleep: { _ in }) {
                calls += 1
                throw URLError(.networkConnectionLost)
            }
            XCTFail("expected network error")
        } catch { XCTAssertEqual((error as? URLError)?.code, .networkConnectionLost) }
        XCTAssertEqual(calls, 3)
        calls = 0
        do {
            try await RelayHTTPClient.retryTransient(sleep: { _ in throw CancellationError() }) {
                calls += 1
                throw URLError(.timedOut)
            }
            XCTFail("expected cancellation")
        } catch { XCTAssertTrue(error is CancellationError) }
        XCTAssertEqual(calls, 1)
    }

    func testLogIsBoundedAndIsolatedPerPC() throws {
        let folder = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: folder) }
        let log = ActivityLog(base: folder)
        let first = UUID(), second = UUID()
        let record = ActivityRecord(source: .arrival, command: .turnMonitorOn, message: "릴레이 수신")
        for _ in 0..<52 {
            try log.append(ActivityRecord(source: .dashboard, command: .turnMonitorOff, message: "상태 확인"), device: first)
        }
        try log.append(record, device: second)
        XCTAssertEqual(log.recent(first).count, 50)
        XCTAssertEqual(log.recent(second).map(\.id), [record.id])
        log.remove(first)
        XCTAssertTrue(log.recent(first).isEmpty)
        XCTAssertEqual(log.recent(second).first?.source, .arrival)
    }
}

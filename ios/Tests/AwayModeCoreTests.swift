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
        XCTAssertEqual(config.command(for: .exit), .on)
        XCTAssertEqual(config.command(for: .entry), .off)
        config.onEntry = false
        XCTAssertNil(config.command(for: .entry))
        XCTAssertEqual(config.command(for: .exit), .on)
        config.onEntry = true
        config.onExit = false
        XCTAssertNil(config.command(for: .exit))
        XCTAssertEqual(config.command(for: .entry), .off)
        config.enabled = false
        XCTAssertNil(config.command(for: .entry))
        config.radius = 10
        XCTAssertEqual(config.boundedRadius, 100)
        config.radius = 1024
        XCTAssertEqual(config.boundedRadius, 500)
    }

    func testStateAcceptsDaemonAndWorkerTimestamps() {
        for stamp in ["2026-12-01T01:00:00.123456+00:00", "2026-12-01T01:00:00.123Z", "2026-12-01T01:00:00Z"] {
            XCTAssertNotNil(DeviceState(deviceOnline: false, mode: .normal, lastReason: "relay", lastChangedAt: stamp).changedDate)
        }
        XCTAssertNil(DeviceState(deviceOnline: false, mode: .normal, lastReason: "unknown", lastChangedAt: "").changedDate)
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
        let record = ActivityRecord(source: .arrival, command: .off, message: "릴레이 수신")
        for _ in 0..<52 {
            try log.append(ActivityRecord(source: .dashboard, command: .on, message: "상태 확인"), device: first)
        }
        try log.append(record, device: second)
        XCTAssertEqual(log.recent(first).count, 50)
        XCTAssertEqual(log.recent(second).map(\.id), [record.id])
        log.remove(first)
        XCTAssertTrue(log.recent(first).isEmpty)
        XCTAssertEqual(log.recent(second).first?.source, .arrival)
    }
}

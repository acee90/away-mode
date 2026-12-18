import Foundation
import XCTest
@testable import AwayModeCore

// Exercise URLSession's normal request path without a live account or a paired Ubuntu PC.
private final class FixtureRelay: URLProtocol {
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        guard let url = request.url else { return }
        var body = request.httpBody ?? Data()
        if let stream = request.httpBodyStream {
            stream.open()
            defer { stream.close() }
            var bytes = [UInt8](repeating: 0, count: 128)
            while stream.hasBytesAvailable {
                let n = stream.read(&bytes, maxLength: bytes.count)
                guard n > 0 else { break }
                body.append(contentsOf: bytes.prefix(n))
            }
        }
        let fields = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any]
        let status: Int
        let json: String
        if url.path == "/api/pair/claim" && request.httpMethod == "POST" {
            XCTAssertNil(request.value(forHTTPHeaderField: "Authorization"))
            XCTAssertEqual(request.value(forHTTPHeaderField: "Content-Type"), "application/json")
            if (fields?["code"] as? String) == "482-910" {
                status = 200; json = #"{"deviceId":"pc","clientToken":"client","deviceName":"my-ubuntu"}"#
            } else if (fields?["token"] as? String) == "qr_tok_123" {
                status = 200; json = #"{"deviceId":"pc2","clientToken":"client2","deviceName":"workstation"}"#
            } else {
                status = 404; json = #"{"error":"expired"}"#
            }
        } else if request.value(forHTTPHeaderField: "Authorization") != "Bearer client" {
            status = 401; json = #"{"error":"unauthorized"}"#
        } else if url.path.hasSuffix("/command"), request.httpMethod == "POST", (fields?["action"] as? String) == "on" {
            switch url.path {
            case "/api/device/offline/command":
                status = 503; json = #"{"error":"device_offline"}"#
            case "/api/device/bad-ack/command":
                status = 200; json = #"{"ok":true,"action":"off"}"#
            case "/api/device/pc/command":
                status = 200; json = #"{"ok":true,"action":"on"}"#
            default: status = 400; json = "{}"
            }
        } else if url.path == "/api/device/pc/command", request.httpMethod == "POST", (fields?["action"] as? String) == "set_fan" {
            if (fields?["fan_id"] as? String) == "amdgpu:1",
               (fields?["mode"] as? String) == "manual",
               (fields?["percent"] as? Int) == 60 {
                status = 200; json = #"{"ok":true,"action":"set_fan"}"#
            } else {
                status = 400; json = #"{"error":"invalid_fan_command"}"#
            }
        } else if url.path == "/api/device/online/status" && request.httpMethod == "GET" {
            status = 200
            json = #"{"deviceOnline":true,"mode":"REMOTE","lastReason":"relay","lastChangedAt":""}"#
        } else if url.path == "/api/device/pc/status" && request.httpMethod == "GET" {
            status = 200
            json = #"{"deviceOnline":false,"mode":"REMOTE","state":"on","lastReason":"relay","lastChangedAt":"2026-11-30T12:00:00Z"}"#
        } else {
            status = 404; json = "{}"
        }
        let response = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(json.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}

final class RelayHTTPTests: XCTestCase {
    private let base = URL(string: "https://relay.example")!
    private var api: RelayHTTPClient {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [FixtureRelay.self]
        return RelayHTTPClient(session: URLSession(configuration: config))
    }
    private func device(_ id: String, token: String = "client") -> PairingCredentials {
        PairingCredentials(id: UUID(), relay: base, deviceId: id, clientToken: token, name: "PC")
    }

    func testClaimAndExpiredCode() async throws {
        let claim = try await api.claim(relay: base, code: "482910")
        XCTAssertEqual(claim.deviceId, "pc")
        XCTAssertEqual(claim.clientToken, "client")
        XCTAssertEqual(claim.deviceName, "my-ubuntu")
        let tokenClaim = try await api.claim(relay: base, token: "qr_tok_123")
        XCTAssertEqual(tokenClaim.deviceId, "pc2")
        XCTAssertEqual(tokenClaim.deviceName, "workstation")
        do { _ = try await api.claim(relay: base, code: "000000"); XCTFail("expected expired code") }
        catch { XCTAssertEqual(error as? RelayError, .expiredCode) }
    }

    func testCommandAcknowledgementMustMatchAction() async throws {
        try await api.command(.turnMonitorOff, device: device("pc"))
        try await api.setFan(fanId: "amdgpu:1", mode: "manual", percent: 60, device: device("pc"))
        do { try await api.command(.turnMonitorOff, device: device("bad-ack")); XCTFail("expected invalid response") }
        catch { XCTAssertEqual(error as? RelayError, .invalidResponse) }
    }

    func testOfflineAndUnauthorizedCommandsDoNotRetry() async {
        for (device, expected) in [(device("offline"), RelayError.offline), (device("pc", token: "revoked"), .unauthorized)] {
            do {
                try await RelayHTTPClient.retryTransient(sleep: { _ in XCTFail("unexpected retry") }) {
                    try await self.api.command(.turnMonitorOff, device: device)
                }
                XCTFail("expected command rejection")
            } catch { XCTAssertEqual(error as? RelayError, expected) }
        }
    }

    func testStatusPreservesOfflineLastState() async throws {
        let state = try await api.status(for: device("pc"))
        XCTAssertFalse(state.deviceOnline)
        XCTAssertEqual(state.mode, .off)
        XCTAssertEqual(state.lastReason, "relay")
        XCTAssertNotNil(state.changedDate)
    }

    func testConfirmationRequiresAnOnlinePCReportingTheRequestedMode() async {
        let online = await api.confirm(.turnMonitorOff, device: device("online"))
        let offline = await api.confirm(.turnMonitorOff, device: device("pc"))
        let unchanged = await api.confirm(.turnMonitorOn, device: device("online"))
        XCTAssertTrue(online)
        XCTAssertFalse(offline)
        XCTAssertFalse(unchanged)
    }

    func testOnlyMissingStatusEndpointFallsBackToWebSocket() async throws {
        let legacy = device("legacy")
        let state = try await api.status(for: legacy) { received, _ in
            XCTAssertEqual(received, legacy)
            return DeviceState(deviceOnline: true, mode: .on, lastReason: "relay", lastChangedAt: "")
        }
        XCTAssertEqual(state.mode, .on)
        do {
            _ = try await api.status(for: device("pc", token: "revoked")) { _, _ in
                XCTFail("unauthorized request fell back")
                return state
            }
            XCTFail("expected unauthorized")
        } catch { XCTAssertEqual(error as? RelayError, .unauthorized) }
    }
}

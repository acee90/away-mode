import Foundation

enum RelayError: LocalizedError, Equatable {
    case invalidURL, invalidCode, expiredCode, offline, unauthorized, invalidResponse, noDevice
    case http(Int)

    var errorDescription: String? {
        switch self {
        case .invalidURL: return "QR 코드나 입력한 주소를 확인하세요. HTTPS 릴레이 기본 주소가 필요합니다."
        case .invalidCode: return "PC에 표시된 숫자 6자리를 입력하세요."
        case .expiredCode: return "유효하지 않거나 만료된 코드입니다. PC에서 새 코드를 발급하세요."
        case .offline: return "PC가 오프라인입니다. 우분투의 전원과 릴레이 연결을 확인하세요."
        case .unauthorized: return "인증이 만료되었습니다. PC에서 새 페어링 코드를 발급하세요."
        case .invalidResponse: return "릴레이 응답을 확인할 수 없습니다."
        case .noDevice: return "Away Mode 앱에서 제어할 PC를 선택하세요."
        case .http(let code): return "릴레이가 요청을 처리하지 못했습니다 (HTTP \(code))."
        }
    }
}

enum RelayAddress {
    static let defaultURL = "https://away-mode-relay.outshinelee.workers.dev"

    struct QRPayload: Equatable {
        let relay: URL
        let pairToken: String?
    }

    struct RoomInvite: Equatable {
        let relay: URL
        let roomId: String
        let roomToken: String
    }

    static func parseRoomLink(_ text: String) throws -> RoomInvite {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard var parts = URLComponents(string: trimmed), parts.scheme?.lowercased() == "https",
              let host = parts.host, !host.isEmpty, parts.user == nil, parts.password == nil,
              parts.query == nil,
              let fragment = parts.fragment?.trimmingCharacters(in: .whitespacesAndNewlines), !fragment.isEmpty
        else { throw RelayError.invalidURL }
        let prefix = "/room/"
        guard parts.path.hasPrefix(prefix) else { throw RelayError.invalidURL }
        let roomId = String(parts.path.dropFirst(prefix.count))
        guard !roomId.isEmpty, !roomId.contains("/") else { throw RelayError.invalidURL }
        parts.scheme = "https"
        parts.host = host.lowercased()
        if parts.port == 443 { parts.port = nil }
        parts.path = ""
        parts.fragment = nil
        guard let url = parts.url else { throw RelayError.invalidURL }
        return RoomInvite(relay: url, roomId: roomId, roomToken: fragment)
    }

    static func parse(_ text: String) throws -> URL {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard var parts = URLComponents(string: trimmed), parts.scheme?.lowercased() == "https",
              let host = parts.host, !host.isEmpty, parts.user == nil, parts.password == nil,
              parts.query == nil, parts.fragment == nil, ["", "/"].contains(parts.path)
        else { throw RelayError.invalidURL }
        parts.scheme = "https"
        parts.host = host.lowercased()
        if parts.port == 443 { parts.port = nil }
        parts.path = ""
        guard let url = parts.url else { throw RelayError.invalidURL }
        return url
    }

    static func parseQR(_ text: String) throws -> QRPayload {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard var parts = URLComponents(string: trimmed), parts.scheme?.lowercased() == "https",
              let host = parts.host, !host.isEmpty, parts.user == nil, parts.password == nil,
              parts.query == nil
        else { throw RelayError.invalidURL }
        let fragment = parts.fragment?.trimmingCharacters(in: .whitespacesAndNewlines)
        let path = parts.path
        let pairToken: String?
        if path == "/pair", let fragment, !fragment.isEmpty {
            pairToken = fragment
        } else if ["", "/"].contains(path), fragment == nil {
            pairToken = nil
        } else {
            throw RelayError.invalidURL
        }
        parts.scheme = "https"
        parts.host = host.lowercased()
        if parts.port == 443 { parts.port = nil }
        parts.path = ""
        parts.fragment = nil
        guard let url = parts.url else { throw RelayError.invalidURL }
        return QRPayload(relay: url, pairToken: pairToken)
    }

    static func pairingCode(_ text: String) throws -> String {
        let digits = text.replacingOccurrences(of: "-", with: "")
        guard digits.utf8.count == 6, digits.utf8.allSatisfy({ (48...57).contains($0) })
        else { throw RelayError.invalidCode }
        return "\(digits.prefix(3))-\(digits.suffix(3))"
    }
}

// A relay token and one-time code are scoped to the origin chosen during pairing.
private final class NoRedirects: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

struct RelayHTTPClient {
    static let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.urlCache = nil
        config.timeoutIntervalForRequest = 5
        return URLSession(configuration: config, delegate: NoRedirects(), delegateQueue: nil)
    }()
    var session: URLSession = Self.session

    struct Claim: Decodable {
        let deviceId: String
        let clientToken: String
        var deviceName: String? = nil
    }

    func claim(relay: URL, code: String) async throws -> Claim {
        var request = URLRequest(url: relay.appendingPathComponent("api/pair/claim"))
        try post(["code": RelayAddress.pairingCode(code)], to: &request)
        let data = try await perform(request, pairing: true)
        let claim = try JSONDecoder().decode(Claim.self, from: data)
        guard !claim.deviceId.isEmpty, !claim.clientToken.isEmpty else { throw RelayError.invalidResponse }
        return claim
    }

    func claim(relay: URL, token: String) async throws -> Claim {
        let cleanToken = token.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanToken.isEmpty else { throw RelayError.invalidCode }
        var request = URLRequest(url: relay.appendingPathComponent("api/pair/claim"))
        try post(["token": cleanToken], to: &request)
        let data = try await perform(request, pairing: true)
        let claim = try JSONDecoder().decode(Claim.self, from: data)
        guard !claim.deviceId.isEmpty, !claim.clientToken.isEmpty else { throw RelayError.invalidResponse }
        return claim
    }

    func revoke(device: PairingCredentials) async {
        var req = request(for: device, endpoint: "revoke")
        req.httpMethod = "POST"
        _ = try? await session.data(for: req)
    }

    struct RoomDevice: Decodable, Equatable {
        let deviceId: String
        let name: String
        let clientToken: String
    }

    private struct RoomSnapshot: Decodable {
        let devices: [RoomDevice]
    }

    func fetchRoom(_ invite: RelayAddress.RoomInvite) async throws -> [RoomDevice] {
        let url = invite.relay.appending(path: "api/rooms").appending(component: invite.roomId)
        var req = URLRequest(url: url)
        req.setValue("Bearer " + invite.roomToken, forHTTPHeaderField: "Authorization")
        let data = try await perform(req)
        return try JSONDecoder().decode(RoomSnapshot.self, from: data).devices
    }

    func setPowerProfile(_ profile: PowerProfileMode, device: PairingCredentials) async throws {
        var req = request(for: device, endpoint: "command")
        try post(["action": "set_power_profile", "profile": profile.rawValue], to: &req)
        _ = try await perform(req)
    }

    func setFan(fanId: String, mode: String, percent: Int?, device: PairingCredentials) async throws {
        struct FanRequestPayload: Encodable {
            let action = "set_fan"
            let fanId: String
            let mode: String
            let percent: Int?

            enum CodingKeys: String, CodingKey {
                case action, mode, percent
                case fanId = "fan_id"
            }
        }
        var req = request(for: device, endpoint: "command")
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONEncoder().encode(FanRequestPayload(fanId: fanId, mode: mode, percent: percent))
        _ = try await perform(req)
    }

    private func request(for device: PairingCredentials, endpoint: String) -> URLRequest {
        let url = device.relay.appending(path: "api/device").appending(component: device.deviceId).appending(component: endpoint)
        var request = URLRequest(url: url)
        request.setValue("Bearer " + device.clientToken, forHTTPHeaderField: "Authorization")
        return request
    }

    func command(_ command: PCCommand, device: PairingCredentials) async throws {
        struct Acknowledgment: Decodable { let ok: Bool; let action: PCCommand }
        var request = request(for: device, endpoint: "command")
        try post(["action": command.rawValue], to: &request)
        let data = try await perform(request)
        let ack = try JSONDecoder().decode(Acknowledgment.self, from: data)
        guard ack.ok, ack.action == command else { throw RelayError.invalidResponse }
    }

    func status(for device: PairingCredentials,
                fallback: (PairingCredentials, URLSession) async throws -> DeviceState = RelayWebSocketClient.snapshot(for:session:)) async throws -> DeviceState {
        do {
            let data = try await perform(request(for: device, endpoint: "status"))
            return try JSONDecoder().decode(DeviceState.self, from: data)
        } catch RelayError.http(404) {
            // Original relay deployments send the same snapshot as the first WebSocket frame.
            return try await fallback(device, session)
        }
    }

    // A command ACK only means it was forwarded. Limit confirmation reads to the background time budget.
    func confirm(_ command: PCCommand, device: PairingCredentials) async -> Bool {
        await withTaskGroup(of: Bool.self) { group in
            group.addTask {
                for delay: Duration in [.zero, .milliseconds(450), .seconds(1)] {
                    do {
                        try await Task.sleep(for: delay)
                        let state = try await status(for: device)
                        guard state.deviceOnline else { return false }
                        if state.hasReport, state.mode == command.mode { return true }
                    } catch { return false }
                }
                return false
            }
            group.addTask {
                try? await Task.sleep(for: .seconds(3))
                return false
            }
            let confirmed = await group.next() ?? false
            group.cancelAll()
            return confirmed
        }
    }

    private func post(_ fields: [String: String], to request: inout URLRequest) throws {
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(fields)
    }

    private func perform(_ request: URLRequest, pairing: Bool = false) async throws -> Data {
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw RelayError.invalidResponse }
        switch http.statusCode {
        case 200..<300: return data
        case 401, 403: throw RelayError.unauthorized
        case 404 where pairing: throw RelayError.expiredCode
        case 503 where (try? JSONDecoder().decode([String: String].self, from: data))?["error"] == "device_offline":
            throw RelayError.offline
        default: throw RelayError.http(http.statusCode)
        }
    }

    static func retryTransient(
        sleep: (Duration) async throws -> Void = { try await Task.sleep(for: $0) },
        operation: () async throws -> Void
    ) async throws {
        let delays: [Duration] = [.seconds(3), .seconds(7)]
        for attempt in 0...delays.count {
            try Task.checkCancellation()
            do {
                try await operation()
                return
            } catch {
                let retryable: Bool
                if let error = error as? URLError {
                    retryable = [.notConnectedToInternet, .networkConnectionLost, .timedOut,
                                 .cannotConnectToHost, .cannotFindHost, .dnsLookupFailed,
                                 .dataNotAllowed].contains(error.code)
                } else if case RelayError.http(let code) = error {
                    retryable = (500...599).contains(code)
                } else {
                    retryable = false
                }
                guard retryable, attempt < delays.count else { throw error }
                try await sleep(delays[attempt])
            }
        }
    }
}

import Foundation

enum RelayWebSocketClient {
    static func endpoint(for device: PairingCredentials) throws -> URL {
        guard var url = URLComponents(url: device.relay, resolvingAgainstBaseURL: false) else { throw RelayError.invalidURL }
        url.scheme = "wss"
        url.path = "/ws/client"
        url.queryItems = [URLQueryItem(name: "device_id", value: device.deviceId),
                          URLQueryItem(name: "token", value: device.clientToken)]
        url.percentEncodedQuery = url.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        guard let endpoint = url.url else { throw RelayError.invalidURL }
        return endpoint
    }

    static func open(for device: PairingCredentials, session: URLSession = RelayHTTPClient.session) throws -> URLSessionWebSocketTask {
        let socket = session.webSocketTask(with: try endpoint(for: device))
        socket.resume()
        return socket
    }

    static func nextState(on socket: URLSessionWebSocketTask) async throws -> DeviceState {
        struct Envelope: Decodable { let type: String }
        while !Task.isCancelled {
            let data: Data
            switch try await socket.receive() {
            case .string(let text): data = Data(text.utf8)
            case .data(let bytes): data = bytes
            @unknown default: continue
            }
            guard try JSONDecoder().decode(Envelope.self, from: data).type == "state" else { continue }
            return try JSONDecoder().decode(DeviceState.self, from: data)
        }
        throw CancellationError()
    }

    static func send(_ command: PCCommand, on socket: URLSessionWebSocketTask) async throws {
        let data = try JSONEncoder().encode(["type": "command", "action": command.rawValue])
        try await socket.send(.string(String(decoding: data, as: UTF8.self)))
    }

    static func sendPowerProfile(_ profile: PowerProfileMode, on socket: URLSessionWebSocketTask) async throws {
        let data = try JSONEncoder().encode(["type": "command", "action": "set_power_profile", "profile": profile.rawValue])
        try await socket.send(.string(String(decoding: data, as: UTF8.self)))
    }

    static func sendFanControl(fanId: String, mode: String, percent: Int?, on socket: URLSessionWebSocketTask) async throws {
        struct FanCommandPayload: Encodable {
            let type = "command"
            let action = "set_fan"
            let fanId: String
            let mode: String
            let percent: Int?

            enum CodingKeys: String, CodingKey {
                case type, action, mode, percent
                case fanId = "fan_id"
            }
        }
        let data = try JSONEncoder().encode(FanCommandPayload(fanId: fanId, mode: mode, percent: percent))
        try await socket.send(.string(String(decoding: data, as: UTF8.self)))
    }

    static func snapshot(for device: PairingCredentials, session: URLSession) async throws -> DeviceState {
        let socket = try open(for: device, session: session)
        let timeout = Task {
            try await Task.sleep(for: .seconds(5))
            socket.cancel(with: .goingAway, reason: nil)
        }
        defer {
            timeout.cancel()
            socket.cancel(with: .normalClosure, reason: nil)
        }
        return try await withTaskCancellationHandler {
            try await nextState(on: socket)
        } onCancel: {
            socket.cancel(with: .goingAway, reason: nil)
        }
    }
}

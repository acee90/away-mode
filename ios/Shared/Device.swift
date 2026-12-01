import Foundation

enum PCMode: String, Codable {
    case normal = "NORMAL"
    case remote = "REMOTE"
}

enum PCCommand: String, Codable {
    case on, off

    var mode: PCMode { self == .on ? .remote : .normal }
}

struct DeviceState: Decodable, Equatable {
    let deviceOnline: Bool
    let mode: PCMode
    let lastReason: String
    let lastChangedAt: String

    var changedDate: Date? {
        (try? Date(lastChangedAt, strategy: .iso8601.time(includingFractionalSeconds: true)))
            ?? (try? Date(lastChangedAt, strategy: .iso8601))
    }
}

struct HomePoint: Codable, Equatable {
    var latitude: Double
    var longitude: Double
}

enum HomeEvent {
    case exit, entry
}

struct GeofenceConfig: Codable, Equatable {
    static let radiusRange: ClosedRange<Double> = 100...500
    var center: HomePoint?
    var radius: Double = 150
    var enabled = false
    var onExit = true
    var onEntry = true
    var notify = true

    var boundedRadius: Double {
        min(max(radius, Self.radiusRange.lowerBound), Self.radiusRange.upperBound)
    }

    func command(for event: HomeEvent) -> PCCommand? {
        guard enabled, center != nil else { return nil }
        switch event {
        case .exit: return onExit ? .on : nil
        case .entry: return onEntry ? .off : nil
        }
    }
}

struct PairingCredentials: Codable, Identifiable, Equatable {
    let id: UUID
    let relay: URL
    let deviceId: String
    var clientToken: String
    var name: String
    var home = GeofenceConfig()
}

struct PairedDevices: Codable, Equatable {
    var devices: [PairingCredentials] = []
    var selectedID: UUID?
    var selected: PairingCredentials? { devices.first { $0.id == selectedID } }

    mutating func pair(relay: URL, deviceId: String, token: String) {
        if let index = devices.firstIndex(where: { $0.relay == relay && $0.deviceId == deviceId }) {
            devices[index].clientToken = token
            selectedID = devices[index].id
        } else {
            let name = devices.isEmpty ? "집 우분투" : "우분투 · " + String(deviceId.suffix(4))
            let device = PairingCredentials(id: UUID(), relay: relay, deviceId: deviceId, clientToken: token, name: name)
            devices.append(device)
            selectedID = device.id
        }
    }

    mutating func remove(_ id: UUID) {
        devices.removeAll { $0.id == id }
        if selectedID == id { selectedID = devices.first?.id }
    }
}

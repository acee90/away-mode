import Foundation

enum MonitorPower: String, Codable {
    case on = "NORMAL"
    case off = "REMOTE"

    var label: String { self == .on ? "모니터 ON" : "모니터 OFF" }
}

enum PCCommand: String, Codable {
    // The relay's on/off values refer to Away Mode, the inverse of monitor power.
    case turnMonitorOn = "off"
    case turnMonitorOff = "on"

    var mode: MonitorPower { self == .turnMonitorOn ? .on : .off }
    var title: String { self == .turnMonitorOn ? "모니터 켜기" : "모니터 끄기" }
}

enum PowerProfileMode: String, CaseIterable, Codable, Identifiable {
    case adaptive
    case powerSaver = "power-saver"
    case balanced
    case performance

    var id: String { rawValue }
    var label: String {
        switch self {
        case .adaptive: return "자동"
        case .powerSaver: return "절전"
        case .balanced: return "균형"
        case .performance: return "고성능"
        }
    }
}

struct PowerPeriodSummary: Decodable, Equatable {
    var normalAvgW: Double? = nil
    var remoteAvgW: Double? = nil
    var deltaW: Double? = nil
    var deltaPercent: Int? = nil
    var savedWh: Double? = nil
    var savedWon: Double? = nil
    var remoteSec: Double? = nil
    var normalSec: Double? = nil

    enum CodingKeys: String, CodingKey {
        case normalAvgW = "normal_avg_w"
        case remoteAvgW = "remote_avg_w"
        case deltaW = "delta_w"
        case deltaPercent = "delta_percent"
        case savedWh = "saved_wh"
        case savedWon = "saved_won"
        case remoteSec = "remote_sec"
        case normalSec = "normal_sec"
    }
}

struct PowerHistory: Decodable, Equatable {
    var today: PowerPeriodSummary? = nil
    var week: PowerPeriodSummary? = nil
    var month: PowerPeriodSummary? = nil
    var quarter: PowerPeriodSummary? = nil
}

struct PowerStats: Decodable, Equatable {
    var normalAvgW: Double? = nil
    var remoteAvgW: Double? = nil
    var monitorEstW: Double? = nil
    var deltaW: Double? = nil
    var deltaPercent: Int? = nil
    var savedWh: Double? = nil
    var savedWon: Double? = nil
    var history: PowerHistory? = nil

    enum CodingKeys: String, CodingKey {
        case normalAvgW = "normal_avg_w"
        case remoteAvgW = "remote_avg_w"
        case monitorEstW = "monitor_est_w"
        case deltaW = "delta_w"
        case deltaPercent = "delta_percent"
        case savedWh = "saved_wh"
        case savedWon = "saved_won"
        case history
    }
}

struct FanTelemetry: Decodable, Equatable, Identifiable {
    let id: String
    let name: String
    let driver: String
    let channel: Int
    var rpm: Int? = nil
    var minRpm: Int? = nil
    var maxRpm: Int? = nil
    var percent: Int? = nil
    var mode: String
    var controllable: Bool
    var writable: Bool

    enum CodingKeys: String, CodingKey {
        case id, name, driver, channel, rpm, percent, mode, controllable, writable
        case minRpm = "min_rpm"
        case maxRpm = "max_rpm"
    }

    var modeLabel: String {
        switch mode {
        case "auto": return "자동"
        case "manual": return "수동"
        case "full": return "최대"
        default: return "읽기 전용"
        }
    }
}

struct PowerTelemetry: Decodable, Equatable {
    var profile: String? = nil
    var profileMode: String? = nil
    var cpuRaplAvailable: Bool? = nil
    var cpuPercent: Double? = nil
    var memUsedPercent: Double? = nil
    var cpuTempC: Double? = nil
    var gpuTempC: Double? = nil
    var cpuPowerW: Double? = nil
    var gpuPowerW: Double? = nil
    var totalPowerW: Double? = nil
    var fans: [FanTelemetry]? = nil
    var fanFailsafeTempC: Double? = nil
    var fanFailsafeTriggered: Bool? = nil
    var stats: PowerStats? = nil

    enum CodingKeys: String, CodingKey {
        case profile
        case profileMode = "profile_mode"
        case cpuRaplAvailable = "cpu_rapl_available"
        case cpuPercent = "cpu_percent"
        case memUsedPercent = "mem_used_percent"
        case cpuTempC = "cpu_temp_c"
        case gpuTempC = "gpu_temp_c"
        case cpuPowerW = "cpu_power_w"
        case gpuPowerW = "gpu_power_w"
        case totalPowerW = "total_power_w"
        case fans
        case fanFailsafeTempC = "fan_failsafe_temp_c"
        case fanFailsafeTriggered = "fan_failsafe_triggered"
        case stats
    }

    var profileLabel: String {
        switch profile {
        case "power-saver": return "절전"
        case "balanced": return "균형"
        case "performance": return "고성능"
        default: return profile ?? "--"
        }
    }
}

struct DeviceState: Decodable, Equatable {
    let deviceOnline: Bool
    let mode: MonitorPower
    let lastReason: String
    let lastChangedAt: String
    var usage: MonitorUsage? = nil
    var power: PowerTelemetry? = nil

    // A relay with no PC report yet serves NORMAL, "unknown" and an empty timestamp.
    var hasReport: Bool { !(mode == .on && lastReason == "unknown" && lastChangedAt.isEmpty) }

    var changedDate: Date? {
        (try? Date(lastChangedAt, strategy: .iso8601.time(includingFractionalSeconds: true)))
            ?? (try? Date(lastChangedAt, strategy: .iso8601))
    }

    func offSession(at date: Date) -> MonitorOffSession? {
        guard deviceOnline, mode == .off, let start = changedDate, start <= date else { return nil }
        return MonitorOffSession(seconds: date.timeIntervalSince(start))
    }

    var changeSource: String? {
        switch lastReason {
        case "boot_init": return "PC 서비스 시작"
        case "daemon_shutdown": return "PC 서비스 종료"
        case "gui", "tray": return "PC에서 변경"
        case "relay": return "원격 요청"
        case "webhook", "api": return "외부 앱 요청"
        case "client", "cli", "cli_ssh", "manual", "toggle": return "수동 조작"
        case "failsafe_mouse_right_click": return "마우스 우클릭으로 복구"
        case "failsafe_keyboard_esc", "failsafe_keyboard_shortcut": return "키보드로 복구"
        case "display_woke_to_normal": return "물리 입력으로 복귀"
        case "", "unknown", "sync": return nil
        default: return lastReason
        }
    }
}

struct MonitorOffSession {
    static let watts = 30
    static let wonPerKWh = 200
    let seconds: TimeInterval

    var kilowattHours: Double { seconds / 3600 * Double(Self.watts) / 1000 }
    var won: Double { kilowattHours * Double(Self.wonPerKWh) }

    var durationText: String {
        Duration.seconds(seconds.rounded(.down)).formatted(.units(
            allowed: [.days, .hours, .minutes, .seconds], width: .wide, maximumUnitCount: 2,
            fractionalPart: .hide(rounded: .down)
        ).locale(Locale(identifier: "ko_KR")))
    }

    var clockText: String {
        let total = Int(max(0, seconds))
        return String(format: "%02d:%02d:%02d", total / 3600, total / 60 % 60, total % 60)
    }

    var hoursAndMinutesText: String {
        if seconds <= 0 { return "0분" }
        if seconds < 60 { return "1분 미만" }
        return Duration.seconds(seconds).formatted(.units(allowed: [.hours, .minutes], width: .wide,
            fractionalPart: .hide(rounded: .down)).locale(Locale(identifier: "ko_KR")))
    }

    var energyText: String {
        let wattHours = kilowattHours * 1000
        if seconds == 0 { return "0 Wh" }
        if wattHours < 1 { return "1 Wh 미만" }
        if kilowattHours < 1 { return "\(Int(wattHours)) Wh" }
        return "\(kilowattHours.formatted(.number.precision(.fractionLength(0...2)))) kWh"
    }

    var costText: String {
        if seconds == 0 { return "0원" }
        return won < 1 ? "1원 미만" : "\(Int(won.rounded()).formatted())원"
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
        case .exit: return onExit ? .turnMonitorOff : nil
        case .entry: return onEntry ? .turnMonitorOn : nil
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

    mutating func pair(relay: URL, deviceId: String, token: String, name: String? = nil) {
        let cleanName = name?.trimmingCharacters(in: .whitespacesAndNewlines)
        if let index = devices.firstIndex(where: { $0.relay == relay && $0.deviceId == deviceId }) {
            devices[index].clientToken = token
            selectedID = devices[index].id
        } else {
            let resolvedName = (cleanName?.isEmpty == false ? cleanName! : nil)
                ?? (devices.isEmpty ? "집 우분투" : "우분투 · " + String(deviceId.suffix(4)))
            let device = PairingCredentials(id: UUID(), relay: relay, deviceId: deviceId, clientToken: token, name: resolvedName)
            devices.append(device)
            selectedID = device.id
        }
    }

    mutating func remove(_ id: UUID) {
        devices.removeAll { $0.id == id }
        if selectedID == id { selectedID = devices.first?.id }
    }
}

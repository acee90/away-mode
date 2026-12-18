import Foundation
import Observation
import WidgetKit

@MainActor @Observable
final class AwayModeStore {
    enum Connection { case idle, connecting, connected, retrying, unauthorized }

    private let keychain = KeychainStore()
    private let api = RelayHTTPClient()
    private let log = ActivityLog()
    let geofences = GeofenceManager()
    private(set) var roster = PairedDevices()
    private(set) var loaded = false
    private(set) var loadError: String?
    private(set) var connection = Connection.idle
    private(set) var state: DeviceState?
    private(set) var pending: PCCommand?
    private(set) var records: [ActivityRecord] = []
    var notice: String?
    private var foreground = false
    @ObservationIgnored private var connectionTask: Task<Void, Never>?
    @ObservationIgnored private var socket: URLSessionWebSocketTask?
    @ObservationIgnored private var commandTask: Task<Void, Never>?
    #if DEBUG
    @ObservationIgnored private var isPreview = false
    #endif

    var selected: PairingCredentials? { roster.selected }
    var canControl: Bool { connection == .connected && state?.deviceOnline == true && state?.hasReport == true && pending == nil }

    init() {
        geofences.onRecord = { [weak self] in
            self?.refreshLog()
            self?.refreshWidgets()
        }
    }

    func restore() {
        do {
            let saved = try keychain.load()
            apply(saved)
            loadError = nil
            loaded = true
            if foreground, connectionTask == nil, let selected { connect(selected) }
        } catch {
            loadError = error.localizedDescription
        }
    }

    func setForeground(_ active: Bool) {
        guard foreground != active else { return }
        foreground = active
        if active {
            restore()
        } else {
            disconnect()
        }
    }

    func pair(address: String, code: String) async throws {
        let base = try RelayAddress.parse(address)
        let response = try await api.claim(relay: base, code: code)
        var updated = roster
        updated.pair(relay: base, deviceId: response.deviceId, token: response.clientToken, name: response.deviceName)
        try save(updated)
    }

    func pair(address: URL, token: String) async throws {
        let response = try await api.claim(relay: address, token: token)
        var updated = roster
        updated.pair(relay: address, deviceId: response.deviceId, token: response.clientToken, name: response.deviceName)
        try save(updated)
    }

    func importRoom(link: String) async throws -> Int {
        let invite = try RelayAddress.parseRoomLink(link)
        return try await importRoom(invite: invite)
    }

    func importRoom(invite: RelayAddress.RoomInvite) async throws -> Int {
        let devices = try await api.fetchRoom(invite)
        guard !devices.isEmpty else { throw ConfigurationError("가져올 PC가 없는 Room입니다.") }
        var updated = roster
        for item in devices {
            updated.pair(relay: invite.relay, deviceId: item.deviceId, token: item.clientToken, name: item.name)
        }
        try save(updated)
        return devices.count
    }

    func setPowerProfile(_ profile: PowerProfileMode) {
        guard let selected else { return }
        if let socket {
            Task {
                do {
                    try await RelayWebSocketClient.sendPowerProfile(profile, on: socket)
                } catch {
                    do { try await api.setPowerProfile(profile, device: selected) }
                    catch { self.notice = error.localizedDescription }
                }
            }
        } else {
            Task {
                do { try await api.setPowerProfile(profile, device: selected) }
                catch { self.notice = error.localizedDescription }
            }
        }
    }

    func setFan(fanId: String, mode: String, percent: Int? = nil) {
        guard let selected else { return }
        if let socket {
            Task {
                do {
                    try await RelayWebSocketClient.sendFanControl(fanId: fanId, mode: mode, percent: percent, on: socket)
                } catch {
                    do { try await api.setFan(fanId: fanId, mode: mode, percent: percent, device: selected) }
                    catch { self.notice = error.localizedDescription }
                }
            }
        } else {
            Task {
                do { try await api.setFan(fanId: fanId, mode: mode, percent: percent, device: selected) }
                catch { self.notice = error.localizedDescription }
            }
        }
    }

    func select(_ id: UUID) {
        guard roster.devices.contains(where: { $0.id == id }), id != roster.selectedID else { return }
        var updated = roster
        updated.selectedID = id
        do { try save(updated) } catch { notice = error.localizedDescription }
    }

    func rename(_ name: String, id: UUID) throws {
        let name = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { throw ConfigurationError("PC 이름을 입력하세요.") }
        guard let index = roster.devices.firstIndex(where: { $0.id == id }) else { throw RelayError.noDevice }
        var updated = roster
        updated.devices[index].name = name
        try save(updated)
    }

    func configure(_ home: GeofenceConfig, id: UUID) throws {
        guard let index = roster.devices.firstIndex(where: { $0.id == id }) else { throw RelayError.noDevice }
        if home.enabled {
            guard home.center != nil, home.onExit || home.onEntry else {
                throw ConfigurationError("집 위치와 동작을 한 가지 이상 지정하세요.")
            }
            let otherRegions = roster.devices.filter { $0.id != id && $0.home.enabled }
            guard otherRegions.count < 20 else { throw ConfigurationError("위치 자동화는 최대 20대까지 설정할 수 있습니다.") }
        }
        var updated = roster
        updated.devices[index].home = home
        updated.devices[index].home.radius = home.boundedRadius
        try save(updated)
    }

    func unpair(_ id: UUID) throws {
        let removedDevice = roster.devices.first(where: { $0.id == id })
        var updated = roster
        updated.remove(id)
        try save(updated)
        log.remove(id)
        ObservedUsageStore.remove(id)
        if let removedDevice {
            let api = self.api
            Task { await api.revoke(device: removedDevice) }
        }
    }

    private func save(_ updated: PairedDevices) throws {
        try keychain.save(updated)
        apply(updated)
        refreshWidgets()
    }

    private func apply(_ updated: PairedDevices) {
        let next = updated.selected
        let changed = selected?.id != next?.id || selected?.clientToken != next?.clientToken
        if changed {
            disconnect()
            state = nil
            notice = nil
        }
        roster = updated
        geofences.reconcile(updated.devices)
        refreshLog()
        if changed, foreground, let next { connect(next) }
    }

    func refreshLog() { records = selected.map { log.recent($0.id) } ?? [] }

    private func refreshWidgets() {
        WidgetCenter.shared.reloadTimelines(ofKind: SharedContainer.widgetKind)
        if #available(iOS 18.0, *) { ControlCenter.shared.reloadControls(ofKind: SharedContainer.controlKind) }
    }

    private func disconnect() {
        stopRecording()
        connectionTask?.cancel()
        connectionTask = nil
        socket?.cancel(with: .goingAway, reason: nil)
        socket = nil
        if pending != nil { finishCommand("연결이 종료되어 PC 상태를 확인할 수 없습니다.", failed: true) }
        connection = .idle
    }

    private func stopRecording() {
        guard connection == .connected, let device = selected, let usage = state?.usage,
              usage.recordedOnPhone == true, usage.activeSince != nil else { return }
        let stopped = usage.stopping(at: .now)
        state?.usage = stopped
        ObservedUsageStore.save(stopped, for: device.id)
    }

    private func connect(_ device: PairingCredentials) {
        connection = .connecting
        connectionTask = Task {
            var delay = 1
            while !Task.isCancelled {
                do {
                    let ws = try RelayWebSocketClient.open(for: device)
                    socket = ws
                    while !Task.isCancelled {
                        var update = try await RelayWebSocketClient.nextState(on: ws)
                        guard !Task.isCancelled, socket === ws else { return }
                        delay = 1
                        if update.usage == nil {
                            let previous = state?.usage?.recordedOnPhone == true ? state?.usage : ObservedUsageStore.load(device.id)
                            update.usage = MonitorUsage.observing(update, after: previous,
                                                                  continuous: connection == .connected && state?.deviceOnline == true, at: .now)
                            if let usage = update.usage { ObservedUsageStore.save(usage, for: device.id) }
                        }
                        let changed = state != update
                        connection = .connected
                        state = update
                        if let pending, !update.deviceOnline {
                            finishCommand("PC 연결이 끊겨 \(pending.mode.label) 상태를 확인할 수 없습니다.", failed: true)
                        } else if update.hasReport, pending?.mode == update.mode {
                            finishCommand("PC에서 \(update.mode.label) 상태를 확인했습니다.", failed: false)
                        }
                        if changed { refreshWidgets() }
                    }
                } catch {
                    guard !Task.isCancelled else { return }
                    stopRecording()
                    let status = (socket?.response as? HTTPURLResponse)?.statusCode
                    socket?.cancel(with: .goingAway, reason: nil)
                    socket = nil
                    if pending != nil { finishCommand("릴레이 연결이 끊겨 PC 상태를 확인할 수 없습니다.", failed: true) }
                    if status == 401 || status == 403 {
                        connection = .unauthorized
                        notice = RelayError.unauthorized.localizedDescription
                        connectionTask = nil
                        return
                    }
                    connection = .retrying
                    do { try await Task.sleep(for: .seconds(delay)) } catch { return }
                    delay = min(delay * 2, 30)
                }
            }
        }
    }

    func send(_ command: PCCommand) {
        guard canControl, state?.mode != command.mode else { return }
        #if DEBUG
        if isPreview {
            let now = Date()
            var update = DeviceState(deviceOnline: true, mode: command.mode, lastReason: "relay",
                                     lastChangedAt: now.ISO8601Format())
            update.usage = MonitorUsage.observing(update, after: state?.usage, continuous: true, at: now)
            update.usage?.recordedOnPhone = nil
            state = update
            return
        }
        #endif
        guard let socket else { return }
        pending = command
        notice = nil
        commandTask = Task {
            do {
                try Task.checkCancellation()
                try await RelayWebSocketClient.send(command, on: socket)
                try await Task.sleep(for: .seconds(8))
                if !Task.isCancelled { finishCommand("PC 응답이 늦어지고 있습니다. 모니터 상태를 확인하세요.", failed: true) }
            } catch {
                if !Task.isCancelled { finishCommand("전환 요청을 보내지 못했습니다.", failed: true) }
            }
        }
    }

    private func finishCommand(_ message: String, failed: Bool) {
        guard let command = pending, let id = selected?.id else { return }
        pending = nil
        commandTask?.cancel()
        commandTask = nil
        if failed { notice = message }
        let record = ActivityRecord(source: .dashboard, command: command, message: message, failed: failed)
        do { try log.append(record, device: id) } catch { notice = "실행 기록을 저장하지 못했습니다." }
        refreshLog()
    }
}

struct ConfigurationError: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

#if DEBUG
extension AwayModeStore {
    static func preview(_ mode: MonitorPower) -> AwayModeStore {
        let store = AwayModeStore()
        let device = PairingCredentials(id: UUID(), relay: URL(string: "https://preview.invalid")!,
                                        deviceId: "preview", clientToken: "", name: "서재 PC")
        store.roster = PairedDevices(devices: [device], selectedID: device.id)
        store.state = .preview(mode)
        store.connection = .connected
        store.loaded = true
        store.isPreview = true
        return store
    }
}
#endif

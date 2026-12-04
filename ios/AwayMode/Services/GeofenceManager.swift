import CoreLocation
import Observation
import UIKit

@MainActor @Observable
final class GeofenceManager: NSObject, @preconcurrency CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    private let prefix = "away-mode.home."
    private let notifications = NotificationService()
    private let api = RelayHTTPClient()
    private var devices: [PairingCredentials]?
    private var starting: [String: CLCircularRegion] = [:]
    private var jobs: [UUID: Job] = [:]
    private var locationCompletion: ((HomePoint) -> Void)?
    var onRecord: (() -> Void)?
    private(set) var authorization: CLAuthorizationStatus = .notDetermined
    private(set) var precise = false
    private(set) var locating = false
    private(set) var monitored: Set<String> = []
    private(set) var errors: [String: String] = [:]
    var locationError: String?

    private struct Job {
        let token: UUID
        let device: PairingCredentials
        let command: PCCommand
        let task: Task<Void, Never>
        let backgroundID: UIBackgroundTaskIdentifier
    }

    override init() {
        super.init()
        manager.desiredAccuracy = kCLLocationAccuracyNearestTenMeters
        manager.delegate = self
        authorization = manager.authorizationStatus
        precise = manager.accuracyAuthorization == .fullAccuracy
    }

    var canMonitor: Bool {
        authorization == .authorizedAlways && precise && CLLocationManager.isMonitoringAvailable(for: CLCircularRegion.self)
    }

    func isMonitoring(_ id: UUID) -> Bool { monitored.contains(identifier(id)) }
    func error(for id: UUID) -> String? { errors[identifier(id)] }
    private func identifier(_ id: UUID) -> String { prefix + id.uuidString }

    func requestAuthorization() {
        switch manager.authorizationStatus {
        case .notDetermined: manager.requestWhenInUseAuthorization()
        case .authorizedWhenInUse: manager.requestAlwaysAuthorization()
        default: break
        }
    }

    func currentLocation(_ completion: @escaping (HomePoint) -> Void) {
        locationError = nil
        locationCompletion = completion
        locating = true
        switch manager.authorizationStatus {
        case .authorizedAlways, .authorizedWhenInUse: manager.requestLocation()
        case .notDetermined: manager.requestWhenInUseAuthorization()
        default:
            locationError = "현재 위치를 사용하려면 설정에서 위치 접근을 허용하세요. 주소 검색이나 지도 이동으로도 집을 지정할 수 있습니다."
            cancelLocation()
        }
    }

    func cancelLocation() {
        locating = false
        locationCompletion = nil
    }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        authorization = manager.authorizationStatus
        precise = manager.accuracyAuthorization == .fullAccuracy
        if let devices { reconcile(devices) }
        if locating {
            switch authorization {
            case .authorizedAlways, .authorizedWhenInUse: manager.requestLocation()
            case .denied, .restricted:
                locationError = "위치 접근 권한을 확인하세요."
                cancelLocation()
            default: break
            }
        }
    }

    func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard locating else { return }
        defer { cancelLocation() }
        guard let location = locations.last, location.horizontalAccuracy >= 0 else {
            locationError = "현재 위치를 확인할 수 없습니다. 주소를 검색하거나 지도를 끌어 위치를 정하세요."
            return
        }
        locationCompletion?(HomePoint(latitude: location.coordinate.latitude, longitude: location.coordinate.longitude))
    }

    func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        if locating { locationError = "현재 위치를 확인할 수 없습니다. 주소를 검색하거나 지도를 끌어 위치를 정하세요." }
        cancelLocation()
    }

    private func region(for device: PairingCredentials) -> CLCircularRegion? {
        let home = device.home
        guard canMonitor, home.enabled, home.onEntry || home.onExit, let point = home.center else { return nil }
        let center = CLLocationCoordinate2D(latitude: point.latitude, longitude: point.longitude)
        let region = CLCircularRegion(center: center, radius: home.boundedRadius, identifier: identifier(device.id))
        region.notifyOnEntry = home.onEntry
        region.notifyOnExit = home.onExit
        return region
    }

    private func matches(_ a: CLCircularRegion, _ b: CLCircularRegion) -> Bool {
        a.identifier == b.identifier && abs(a.center.latitude - b.center.latitude) < 0.000001
            && abs(a.center.longitude - b.center.longitude) < 0.000001 && abs(a.radius - b.radius) < 1
            && a.notifyOnEntry == b.notifyOnEntry && a.notifyOnExit == b.notifyOnExit
    }

    func reconcile(_ updated: [PairingCredentials]) {
        let previous = devices ?? []
        devices = updated
        let wanted = Dictionary(uniqueKeysWithValues: updated.compactMap(region(for:)).map { ($0.identifier, $0) })
        for (id, job) in jobs {
            let old = previous.first { $0.id == id }
            let new = updated.first { $0.id == id }
            if wanted[identifier(id)] == nil || old?.home != new?.home || old?.clientToken != new?.clientToken {
                finish(id, token: job.token)
            }
        }
        // Core Location persists monitored regions across process launches. Keep matching registrations.
        var installed: Set<String> = []
        let existing = manager.monitoredRegions.compactMap { $0 as? CLCircularRegion }
        for region in existing where region.identifier.hasPrefix(prefix) {
            if let desired = wanted[region.identifier], matches(region, desired) {
                installed.insert(region.identifier)
            } else {
                manager.stopMonitoring(for: region)
            }
        }
        for (id, pending) in starting {
            if installed.contains(id) { starting[id] = nil }
            else if wanted[id].map({ matches($0, pending) }) != true {
                manager.stopMonitoring(for: pending)
                starting[id] = nil
            }
        }
        monitored = installed
        errors = errors.filter { wanted[$0.key] != nil }
        for (id, desired) in wanted where !installed.contains(id) && starting[id] == nil {
            errors[id] = nil
            starting[id] = desired
            manager.startMonitoring(for: desired)
        }
    }

    func locationManager(_ manager: CLLocationManager, didStartMonitoringFor region: CLRegion) {
        guard let region = region as? CLCircularRegion, region.identifier.hasPrefix(prefix), let devices else { return }
        guard let device = devices.first(where: { identifier($0.id) == region.identifier }),
              let desired = self.region(for: device) else {
            manager.stopMonitoring(for: region)
            return
        }
        guard matches(region, desired) else { return }
        starting[region.identifier] = nil
        monitored.insert(region.identifier)
        errors[region.identifier] = nil
    }

    func locationManager(_ manager: CLLocationManager, monitoringDidFailFor region: CLRegion?, withError error: Error) {
        guard let id = region?.identifier, id.hasPrefix(prefix) else { return }
        starting[id] = nil
        monitored.remove(id)
        errors[id] = "집 영역을 등록하지 못했습니다. 위치 권한을 확인하고 다시 저장하세요."
    }

    func locationManager(_ manager: CLLocationManager, didExitRegion region: CLRegion) { handle(.exit, region: region) }
    func locationManager(_ manager: CLLocationManager, didEnterRegion region: CLRegion) { handle(.entry, region: region) }

    private func handle(_ event: HomeEvent, region: CLRegion) {
        guard let received = region as? CLCircularRegion, received.identifier.hasPrefix(prefix),
              let id = UUID(uuidString: String(received.identifier.dropFirst(prefix.count))) else { return }
        let token = UUID()
        let source: CommandSource = event == .exit ? .departure : .arrival
        let background = UIApplication.shared.beginBackgroundTask(withName: "Away Mode home transition") { [weak self] in
            guard let self, let job = self.jobs[id], job.token == token else { return }
            let message = "백그라운드 시간이 만료되었습니다. 앱에서 PC 상태를 확인하세요."
            self.record(job.device, source: source, command: job.command, message: message, failed: true)
            if job.device.home.notify { self.notifications.deliver(title: job.device.name, message: message) }
            self.finish(id, token: token)
        }
        var scheduled = false
        defer { if !scheduled && background != .invalid { UIApplication.shared.endBackgroundTask(background) } }
        guard let device = try? KeychainStore().load().devices.first(where: { $0.id == id }),
              let expected = self.region(for: device), matches(expected, received),
              let command = device.home.command(for: event) else { return }
        if let old = jobs[id] {
            if old.command == command { return }
            finish(id, token: old.token)
        }
        let task = Task { [weak self] in
            guard let self else { return }
            defer { self.finish(id, token: token) }
            let message: String
            let failed: Bool
            var shouldNotify = device.home.notify
            do {
                try await RelayHTTPClient.retryTransient {
                    try Task.checkCancellation()
                    try await self.api.command(command, device: device)
                }
                let confirmed = UIApplication.shared.backgroundTimeRemaining > 4
                    ? await self.api.confirm(command, device: device) : false
                message = confirmed ? "\(source.rawValue) 감지 · PC에서 \(command.mode.label) 상태를 확인했습니다."
                    : "\(source.rawValue) 감지 · 전환 요청을 전달했습니다. PC 상태는 앱에서 확인하세요."
                failed = false
            } catch {
                let offline = (error as? RelayError) == .offline
                if offline { shouldNotify = false }
                message = offline
                    ? "PC가 오프라인이라 자동 전환에 실패했습니다."
                    : "자동 전환 요청 실패 · 앱에서 PC 상태를 확인하세요. \(error.localizedDescription)"
                failed = true
            }
            guard !Task.isCancelled, self.jobs[id]?.token == token else { return }
            self.record(device, source: source, command: command, message: message, failed: failed)
            if shouldNotify { self.notifications.deliver(title: device.name, message: message) }
        }
        jobs[id] = Job(token: token, device: device, command: command, task: task, backgroundID: background)
        scheduled = true
    }

    private func record(_ device: PairingCredentials, source: CommandSource, command: PCCommand, message: String, failed: Bool) {
        try? ActivityLog().append(ActivityRecord(source: source, command: command, message: message, failed: failed), device: device.id)
        onRecord?()
    }

    private func finish(_ id: UUID, token: UUID) {
        guard let job = jobs[id], job.token == token else { return }
        jobs[id] = nil
        job.task.cancel()
        if job.backgroundID != .invalid { UIApplication.shared.endBackgroundTask(job.backgroundID) }
    }
}

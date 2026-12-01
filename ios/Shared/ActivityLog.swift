import Foundation

enum CommandSource: String, Codable {
    case dashboard = "앱"
    case widget = "홈 화면 위젯"
    case control = "제어 센터"
    case departure = "외출"
    case arrival = "귀가"
}

struct ActivityRecord: Codable, Identifiable {
    let id: UUID
    let date: Date
    let source: CommandSource
    let command: PCCommand
    let message: String
    let failed: Bool

    var displayMessage: String {
        // Older records stored the relay's mode name in these two phrases.
        message.replacingOccurrences(of: "\(command.mode.rawValue) 모드", with: "\(command.mode.label) 상태")
            .replacingOccurrences(of: "\(command.mode.rawValue) 상태", with: "\(command.mode.label) 상태")
    }

    init(source: CommandSource, command: PCCommand, message: String, failed: Bool = false) {
        id = UUID()
        date = .now
        self.source = source
        self.command = command
        self.message = message
        self.failed = failed
    }
}

struct ActivityLog {
    let base: URL?
    init(base: URL?) { self.base = base }
    init() {
        base = SharedContainer.group.flatMap {
            FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: $0)
        }?.appending(path: "Activity", directoryHint: .isDirectory)
    }

    func recent(_ device: UUID) -> [ActivityRecord] {
        files(for: device).prefix(50).compactMap { url in
            guard let data = try? Data(contentsOf: url) else { return nil }
            return try? JSONDecoder().decode(ActivityRecord.self, from: data)
        }
    }

    // Each process owns its new file. Widget and app writes cannot overwrite one another.
    func append(_ record: ActivityRecord, device: UUID) throws {
        guard let folder = base?.appending(path: device.uuidString, directoryHint: .isDirectory) else { throw CocoaError(.fileNoSuchFile) }
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let name = "\(Int64(record.date.timeIntervalSince1970 * 1000))-\(record.id).json"
        try JSONEncoder().encode(record).write(to: folder.appending(component: name),
                                               options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        for old in files(for: device).dropFirst(50) { try? FileManager.default.removeItem(at: old) }
    }

    func remove(_ device: UUID) {
        guard let folder = base?.appending(path: device.uuidString, directoryHint: .isDirectory) else { return }
        try? FileManager.default.removeItem(at: folder)
    }

    private func files(for device: UUID) -> [URL] {
        guard let folder = base?.appending(path: device.uuidString, directoryHint: .isDirectory),
              let urls = try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
        else { return [] }
        return urls.filter { $0.pathExtension == "json" }.sorted { $0.lastPathComponent > $1.lastPathComponent }
    }
}

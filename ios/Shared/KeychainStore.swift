import Foundation
import Security

enum SharedContainer {
    static var group: String? { Bundle.main.object(forInfoDictionaryKey: "AwayModeAppGroup") as? String }
    static let widgetKind = "AwayMode.Status"
    static let controlKind = "AwayMode.Remote"
}

struct KeychainStore {
    private func itemQuery() throws -> [String: Any] {
        guard let group = SharedContainer.group, !group.isEmpty else {
            throw NSError(domain: "AwayMode.Keychain", code: 1, userInfo: [
                NSLocalizedDescriptionKey: "앱의 공유 그룹 설정을 확인하세요."
            ])
        }
        return [kSecClass as String: kSecClassGenericPassword,
                kSecAttrService as String: "AwayMode.PairedDevices",
                kSecAttrAccount as String: "devices.v1",
                kSecAttrAccessGroup as String: group]
    }

    func load() throws -> PairedDevices {
        var request = try itemQuery()
        request[kSecReturnData as String] = true
        var result: CFTypeRef?
        let status = SecItemCopyMatching(request as CFDictionary, &result)
        if status == errSecItemNotFound { return PairedDevices() }
        try check(status)
        guard let data = result as? Data else { throw CocoaError(.coderReadCorrupt) }
        return try JSONDecoder().decode(PairedDevices.self, from: data)
    }

    // The app is the only writer. Replace atomically so an interrupted edit preserves the previous roster.
    func save(_ roster: PairedDevices) throws {
        let query = try itemQuery()
        if roster.devices.isEmpty {
            let status = SecItemDelete(query as CFDictionary)
            if status != errSecItemNotFound { try check(status) }
            return
        }
        let attributes: [String: Any] = [
            kSecValueData as String: try JSONEncoder().encode(roster),
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlock
        ]
        let status = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        if status == errSecItemNotFound {
            try check(SecItemAdd(query.merging(attributes) { _, new in new } as CFDictionary, nil))
        } else {
            try check(status)
        }
    }

    private func check(_ status: OSStatus) throws {
        guard status == errSecSuccess else {
            let message: String
            switch status {
            case errSecMissingEntitlement:
                message = "앱과 위젯의 서명 및 App Groups 설정을 확인하세요."
            case errSecInteractionNotAllowed, errSecNotAvailable:
                message = "iPhone을 잠금 해제한 후 다시 시도하세요."
            default:
                message = "잠시 후 다시 시도하세요."
            }
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(status), userInfo: [
                NSLocalizedDescriptionKey: "페어링 정보에 접근할 수 없습니다. \(message) (\(status))"
            ])
        }
    }
}

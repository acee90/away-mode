import UserNotifications

struct NotificationService {
    private let center = UNUserNotificationCenter.current()

    func requestAccess() async -> Bool {
        (try? await center.requestAuthorization(options: [.alert, .sound])) == true
    }

    func deliver(title: String, message: String) {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = message
        content.sound = .default
        let request = UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)
        center.add(request, withCompletionHandler: nil)
    }
}

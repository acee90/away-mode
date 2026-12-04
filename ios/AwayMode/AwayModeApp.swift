import SwiftUI
import UserNotifications

@MainActor
final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    let store = AwayModeStore()

    func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        // Location-only launches may never create a foreground scene.
        store.restore()
        UNUserNotificationCenter.current().delegate = self
        return true
    }

    func applicationProtectedDataDidBecomeAvailable(_ application: UIApplication) { store.restore() }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification) async -> UNNotificationPresentationOptions {
        [.banner, .sound]
    }
}

@main
struct AwayModeApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @Environment(\.scenePhase) private var phase
    @State private var path: [DashboardRoute] = []

    var body: some Scene {
        WindowGroup {
            NavigationStack(path: $path) {
                if let error = delegate.store.loadError {
                    ContentUnavailableView {
                        Label("페어링 정보 접근 실패", systemImage: "lock")
                    } description: { Text(error) } actions: {
                        Button("다시 시도") { delegate.store.restore() }
                    }
                } else if !delegate.store.loaded {
                    ProgressView()
                } else if let device = delegate.store.selected {
                    DashboardView(device: device)
                } else {
                    PairingView()
                }
            }
            .onChange(of: delegate.store.roster.selectedID) { _, _ in path = [] }
            .environment(delegate.store)
            .tint(.teal)
            .onChange(of: phase, initial: true) { _, phase in
                if phase == .active { delegate.store.setForeground(true) }
                if phase == .background { delegate.store.setForeground(false) }
            }
        }
    }
}

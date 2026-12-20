import UIKit
import UserNotifications

/// The system's push callbacks, handed to `Notifications`. A token or tap that
/// arrives before SwiftUI has connected the store waits here for it.
final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    var notifications: Notifications? {
        didSet { deliverWaiting() }
    }
    private var waitingToken: Data?
    private var waitingTap: PushTap?

    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        // Never prompts. Without the Push capability this fails, and notifications stay off.
        application.registerForRemoteNotifications()
        return true
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        waitingToken = deviceToken
        deliverWaiting()
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: any Error) {}

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, willPresent notification: UNNotification
    ) async -> UNNotificationPresentationOptions {
        // Cook rings its own timers while the app is in front.
        let kind = notification.request.content.userInfo["kind"] as? String
        return kind == PushTap.cookTimerKind ? [] : [.banner, .sound]
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse
    ) async {
        guard let tap = PushTap(response.notification.request.content.userInfo) else { return }
        await MainActor.run {
            waitingTap = tap
            deliverWaiting()
        }
    }

    private func deliverWaiting() {
        guard let notifications else { return }
        if let token = waitingToken {
            waitingToken = nil
            notifications.received(token: token)
        }
        if let tap = waitingTap {
            waitingTap = nil
            notifications.open(tap)
        }
    }
}

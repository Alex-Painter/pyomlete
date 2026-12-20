import Foundation
import Observation
import UserNotifications

/// The system's notification centre, behind closures so tests can stand in.
struct NotificationsDependencies {
    let api: APIClient
    let navigation: AppNavigation
    var defaults: UserDefaults = .standard
    /// Debug builds are signed for the APNs sandbox, release builds for production.
    var environment: String = {
        #if DEBUG
        "sandbox"
        #else
        "production"
        #endif
    }()
    var askPermission: () async -> Void = {
        _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])
    }
    var schedule: (UNNotificationRequest) -> Void = { request in
        UNUserNotificationCenter.current().add(request, withCompletionHandler: nil)
    }
    var unschedule: ([String]) -> Void = {
        UNUserNotificationCenter.current().removePendingNotificationRequests(withIdentifiers: $0)
    }
}

/// Push notifications (week ready, recipe ready) and the alert for a Cook
/// timer that ends while the app is in the background.
///
/// Inert until the app can receive pushes: the app asks the system for a
/// push token at launch, which never prompts, and only once one arrives
/// (the build has the Push capability) does it ask permission, register the
/// phone with the server or show the toggles in Settings. Without the
/// capability the token never comes and nothing here does anything.
@Observable final class Notifications {
    /// This phone's token, once the system has given one.
    private(set) var token: String?
    private(set) var choices: PushChoices

    @ObservationIgnored private let deps: NotificationsDependencies
    @ObservationIgnored private var sending: Task<Void, Never>?
    /// Home's week card, read again when "Your week is ready" is tapped. Set once Chef exists.
    @ObservationIgnored var reloadWeek: () async -> Void = {}

    private static let askedKey = "notifications.asked"
    private static let weekReadyKey = "notifications.weekReady"
    private static let recipeReadyKey = "notifications.recipeReady"

    init(deps: NotificationsDependencies) {
        self.deps = deps
        let defaults = deps.defaults
        choices = PushChoices(
            weekReady: defaults.object(forKey: Self.weekReadyKey) as? Bool ?? true,
            recipeReady: defaults.object(forKey: Self.recipeReadyKey) as? Bool ?? true)
    }

    var isAvailable: Bool { token != nil }

    /// The system gave this phone a token. Sent to the server each launch, as it can change.
    func received(token: Data) {
        self.token = token.pushToken
        send()
    }

    /// Asked once, the first time the week card shows or a Cook timer starts,
    /// so the question comes when a notification would help.
    func askIfNeeded() async {
        guard isAvailable, !deps.defaults.bool(forKey: Self.askedKey) else { return }
        deps.defaults.set(true, forKey: Self.askedKey)
        await deps.askPermission()
    }

    func setChoices(_ next: PushChoices) {
        guard next != choices else { return }
        choices = next
        deps.defaults.set(next.weekReady, forKey: Self.weekReadyKey)
        deps.defaults.set(next.recipeReady, forKey: Self.recipeReadyKey)
        send()
    }

    /// The latest choices win: a send still going is replaced by this one.
    private func send() {
        guard let token else { return }
        let choices = choices, environment = deps.environment, api = deps.api
        sending?.cancel()
        sending = Task {
            try? await api.registerDevice(token, environment: environment, choices: choices)
        }
    }

    /// Opens what a tapped notification is about. A tap is the user's own
    /// choice, so it may leave Shop or Cook, unlike anything the app does by itself.
    func open(_ tap: PushTap) {
        let navigation = deps.navigation
        switch tap {
        case .week:
            navigation.leaveImmersive()
            navigation.tab = .home
            navigation[.home] = []
            Task { await reloadWeek() }
        case .recipe(let id):
            navigation.leaveImmersive()
            navigation.push(.recipe(id), on: navigation.tab)
        case .cookTimer(let id):
            // Cook reopens on the step and timers it was left on.
            if case .cook(id, _) = navigation.immersive { return }
            navigation.leaveImmersive()
            navigation.startCooking(id)
        }
    }

    /// A Cook timer started: the phone alerts when it ends if Omlete is in the
    /// background. In front, Cook rings it itself.
    func timerStarted(_ timer: CookTimer, recipe: RecipeID, title: String) {
        guard isAvailable else { return }
        let content = UNMutableNotificationContent()
        content.title = "\(timer.label) is done"
        content.body = "\(title), step \(timer.stepIndex + 1)"
        content.sound = .default
        content.userInfo = ["kind": PushTap.cookTimerKind, "recipe_id": recipe.rawValue]
        let trigger = UNTimeIntervalNotificationTrigger(
            timeInterval: max(1, timer.endsAt.timeIntervalSinceNow), repeats: false)
        deps.schedule(UNNotificationRequest(identifier: timer.id.uuidString, content: content, trigger: trigger))
        Task { await askIfNeeded() }
    }

    func timerDismissed(_ id: UUID) {
        deps.unschedule([id.uuidString])
    }
}

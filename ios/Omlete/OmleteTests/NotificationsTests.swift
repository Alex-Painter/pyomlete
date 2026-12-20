import Foundation
import Testing
import UserNotifications
@testable import Omlete

@MainActor struct NotificationsTests {
    private let transport = ScriptedTransport()
    private let navigation = AppNavigation()
    private let defaults = UserDefaults(suiteName: "NotificationsTests.\(UUID())")!
    private let token = Data([0x0a, 0xff, 0x01])

    /// What the fake notification centre was asked.
    @MainActor private final class Centre {
        var asked = 0
        var scheduled: [UNNotificationRequest] = []
        var unscheduled: [String] = []
    }
    private let centre = Centre()

    private func make() -> Notifications {
        let centre = centre
        var deps = NotificationsDependencies(
            api: APIClient(baseURL: URL(string: "http://phone.test")!, transport: transport),
            navigation: navigation, defaults: defaults)
        deps.environment = "sandbox"
        deps.askPermission = { centre.asked += 1 }
        deps.schedule = { centre.scheduled.append($0) }
        deps.unschedule = { centre.unscheduled += $0 }
        return Notifications(deps: deps)
    }

    private var register: ScriptedTransport.Call { .init(method: "PUT", path: "/api/devices/0aff01") }

    private let timer = CookTimer(id: UUID(), label: "Rice", stepIndex: 2, endsAt: .now.addingTimeInterval(600))

    @Test func withoutAPushTokenNothingIsSentAskedOrScheduled() async {
        let notifications = make()

        await notifications.askIfNeeded()
        notifications.setChoices(PushChoices(weekReady: false, recipeReady: true))
        notifications.timerStarted(timer, recipe: "curry", title: "Curry")
        try? await Task.sleep(for: .milliseconds(50))

        #expect(!notifications.isAvailable)
        #expect(transport.calls.isEmpty)
        #expect(centre.asked == 0)
        #expect(centre.scheduled.isEmpty)
    }

    @Test func aTokenRegistersThePhoneWithItsChoicesAndAChangeIsSentAgain() async {
        let notifications = make()

        notifications.received(token: token)
        await eventually { transport.calls == [register] }
        #expect(transport.bodies.last?["environment"] as? String == "sandbox")
        #expect(transport.bodies.last?["week_ready"] as? Bool == true)

        notifications.setChoices(PushChoices(weekReady: false, recipeReady: true))
        await eventually { transport.calls.count == 2 }
        #expect(transport.bodies.last?["week_ready"] as? Bool == false)
        #expect(transport.bodies.last?["recipe_ready"] as? Bool == true)
        #expect(make().choices == PushChoices(weekReady: false, recipeReady: true))
    }

    @Test func permissionIsAskedOnceAndOnlyWithAToken() async {
        let notifications = make()
        notifications.received(token: token)

        await notifications.askIfNeeded()
        await notifications.askIfNeeded()

        #expect(centre.asked == 1)
    }

    @Test func aCookTimerIsScheduledForItsEndAndADismissedOneIsTakenBack() {
        let notifications = make()
        notifications.received(token: token)

        notifications.timerStarted(timer, recipe: "curry", title: "Curry")
        notifications.timerDismissed(timer.id)

        let request = centre.scheduled.first
        #expect(request?.identifier == timer.id.uuidString)
        #expect(request?.content.title == "Rice is done")
        #expect(request.map { PushTap($0.content.userInfo) } == .cookTimer("curry"))
        #expect(centre.unscheduled == [timer.id.uuidString])
    }

    @Test func aPayloadIsReadForWhatItOpens() {
        #expect(PushTap(["kind": "week_ready", "week_of": "2026-12-26"]) == .week)
        #expect(PushTap(["kind": "recipe_ready", "recipe_id": "r1"]) == .recipe("r1"))
        #expect(PushTap(["kind": "recipe_ready"]) == nil)
        #expect(PushTap(["aps": [:]]) == nil)
    }

    @Test func tappingOpensHomeTheRecipeOrCook() async {
        let notifications = make()
        var reloaded = false
        notifications.reloadWeek = { reloaded = true }
        navigation.tab = .recipes
        navigation.startShopping("list")

        notifications.open(.week)
        #expect(navigation.tab == .home && navigation.immersive == nil && navigation[.home].isEmpty)
        await eventually { reloaded }

        notifications.open(.recipe("r1"))
        #expect(navigation[.home] == [.recipe("r1")])

        notifications.open(.cookTimer("curry"))
        #expect(navigation.immersive == .cook("curry", list: nil))
    }
}

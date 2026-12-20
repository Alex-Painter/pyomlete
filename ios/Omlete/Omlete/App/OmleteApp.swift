import SwiftUI

@main
struct OmleteApp: App {
    @UIApplicationDelegateAdaptor private var appDelegate: AppDelegate
    @State private var notifications: Notifications
    @State private var library: Library
    @State private var kitchen: Kitchen
    @State private var chef: Chef
    @State private var intake: RecipeIntake
    @State private var navigation: AppNavigation
    @State private var undo: UndoCenter
    @State private var chefChat: ChefChat
    @State private var calendar = CalendarReader()

    init() {
        let undo = UndoCenter()
        let connectivity = Connectivity()
        let api = APIClient(baseURL: APIEnvironment.baseURL, transport: URLSessionTransport())
        let library = Library(deps: StoreDependencies(
            api: api, disk: ReplicaDisk(), undo: undo, connectivity: connectivity))
        let navigation = AppNavigation()
        let notifications = Notifications(deps: NotificationsDependencies(api: api, navigation: navigation))
        let kitchen = Kitchen(deps: KitchenDependencies(
            api: api, disk: CookDisk(), recipeSaved: { [weak library] in library?.recipeEdited($0) },
            timerStarted: { [weak notifications] in notifications?.timerStarted($0, recipe: $1, title: $2) },
            timerDismissed: { [weak notifications] in notifications?.timerDismissed($0) }))
        let intake = RecipeIntake(deps: IntakeDependencies(api: api, library: library))
        connectivity.onRegain = { [weak library, weak kitchen, weak intake] in
            library?.syncAll()
            kitchen?.resume()
            intake?.resume()
        }
        connectivity.start()
        _library = State(initialValue: library)
        _kitchen = State(initialValue: kitchen)
        let chef = Chef(deps: ChefDependencies(api: api, undo: undo, library: library))
        _chef = State(initialValue: chef)
        notifications.reloadWeek = { [weak chef] in await chef?.week.load() }
        _navigation = State(initialValue: navigation)
        _chefChat = State(initialValue: ChefChat(deps: ChefChatDependencies(
            api: api, undo: undo, library: library, chef: chef, kitchen: kitchen, navigation: navigation)))
        _intake = State(initialValue: intake)
        _undo = State(initialValue: undo)
        _notifications = State(initialValue: notifications)
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(library)
                .environment(kitchen)
                .environment(chef)
                .environment(intake)
                .environment(navigation)
                .environment(undo)
                .environment(chefChat)
                .environment(calendar)
                .environment(notifications)
                .task {
                    appDelegate.notifications = notifications
                }
        }
    }
}

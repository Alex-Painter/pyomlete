import Foundation

/// What tapping one of Omlete's notifications opens, read from its payload.
/// The server sends `kind` with `week_ready` or `recipe_ready` (and `recipe_id`);
/// a Cook timer the phone schedules itself is `cook_timer` with its recipe.
nonisolated enum PushTap: Equatable, Sendable {
    case week
    case recipe(RecipeID)
    case cookTimer(RecipeID)

    static let cookTimerKind = "cook_timer"

    init?(_ payload: [AnyHashable: Any]) {
        let recipe = (payload["recipe_id"] as? String).map { RecipeID($0) }
        switch payload["kind"] as? String {
        case "week_ready": self = .week
        case "recipe_ready": guard let recipe else { return nil }; self = .recipe(recipe)
        case Self.cookTimerKind: guard let recipe else { return nil }; self = .cookTimer(recipe)
        default: return nil
        }
    }
}

/// The notifications this phone wants from the server.
nonisolated struct PushChoices: Equatable, Sendable {
    var weekReady = true
    var recipeReady = true
}

extension Data {
    /// An APNs device token as the server keeps it: lower-case hex.
    nonisolated var pushToken: String { map { String(format: "%02x", $0) }.joined() }
}

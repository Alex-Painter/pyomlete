import Foundation

/// Dragging a week's meal from one evening onto another (`moveMeal` in the
/// web's `lib/week.ts`): an open evening takes it and the one it left
/// empties, a planned evening swaps meals with it. A meal landing on an Out
/// evening turns it back to open, as the server does. Each evening keeps its
/// own Quick night, which belongs to the evening, not the meal. A typed meal
/// moves like a recipe.
nonisolated enum MealMove {
    /// The days to write, the evening dropped on first. Empty when nothing would move.
    static func changes(_ days: [PlanDay], from: PlanDate, to: PlanDate) -> [(date: PlanDate, plan: DayPlan)] {
        guard from != to, let source = days.first(where: { $0.date == from }), source.plan.isPlanned,
              let target = days.first(where: { $0.date == to }), target.plan != source.plan
        else { return [] }
        return [(to, source.plan), (from, target.plan.isPlanned ? target.plan : .open)]
    }
}

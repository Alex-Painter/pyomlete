import Foundation
import Testing
@testable import Omlete

/// Dragging a week's meals between evenings: `moveMeal` in the web's `lib/week.ts` is the spec.
@MainActor struct MealMoveTests {
    private let start = PlanDate(year: 2026, month: 11, day: 29)
    private func day(_ offset: Int) -> PlanDate { start.adding(days: offset) }

    private func week(_ plans: [Int: DayPlan], quick: Set<Int> = []) -> [PlanDay] {
        (0..<7).map { PlanDay(date: day($0), plan: plans[$0] ?? .open, quick: quick.contains($0)) }
    }

    @Test func aMealMovesOntoAnOpenDayAndItsOldDayEmpties() {
        let changes = MealMove.changes(week([1: .meal("pasta")]), from: day(1), to: day(3))
        #expect(changes.map(\.date) == [day(3), day(1)])
        #expect(changes.map(\.plan) == [.meal("pasta"), .open])
    }

    @Test func twoPlannedDaysSwap() {
        let changes = MealMove.changes(week([1: .meal("pasta"), 6: .meal("gnocchi")]), from: day(1), to: day(6))
        #expect(changes.map(\.plan) == [.meal("pasta"), .meal("gnocchi")])
    }

    @Test func anOutEveningTurnsBackToOpenWhenAMealLandsOnIt() {
        let changes = MealMove.changes(week([0: .out, 1: .meal("pasta")]), from: day(1), to: day(0))
        #expect(changes.first?.plan == .meal("pasta"))
    }

    @Test func nothingMovesFromAnEmptyDayOntoItselfOrOntoTheSameMeal() {
        let days = week([1: .meal("pasta"), 3: .meal("pasta")])
        #expect(MealMove.changes(days, from: day(0), to: day(1)).isEmpty)
        #expect(MealMove.changes(days, from: day(1), to: day(1)).isEmpty)
        #expect(MealMove.changes(days, from: day(1), to: day(3)).isEmpty)
    }
}

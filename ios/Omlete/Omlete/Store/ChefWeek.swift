import Foundation
import Observation

/// Chef's week: the plan of five dinners waiting on Home and Discover, and
/// the only writer of it. Owned by `Chef`, so it lives as long as the app.
///
/// Planning waits on a model for minutes, and the list Make the list made
/// fills in as its new ideas save. Both run in tasks this owns, so leaving
/// the screen cancels neither. Nothing here navigates: Open is the banner's,
/// and only a tap runs it.
@Observable final class ChefWeek {
    /// The plan waiting for Make the list, as the server last gave it.
    private var plan: WeekPlan?
    /// A plan hidden by "Not this week" until the server has been told.
    private var skipped: WeekPlanID?
    private(set) var isPlanning = false
    private(set) var isMaking = false
    /// The evenings left out, for the plan they were chosen on: a new plan
    /// starts with every dinner ticked again.
    private var leftOut: (plan: WeekPlanID, days: Set<PlanDate>)?

    @ObservationIgnored private let deps: ChefDependencies
    /// Refreshes the made list until its new ideas have landed on it.
    @ObservationIgnored private var following: Task<Void, Never>?

    init(deps: ChefDependencies) {
        self.deps = deps
    }

    /// The card to show, if any.
    var shown: WeekPlan? {
        plan.flatMap { $0.id == skipped ? nil : $0 }
    }

    /// The evenings of the shown plan left out of Make the list.
    var off: Set<PlanDate> {
        guard let plan = shown, let leftOut, leftOut.plan == plan.id else { return [] }
        return leftOut.days
    }

    /// One tap on a dinner leaves it out, and its evening stays open; a second puts it back.
    func toggle(_ day: PlanDate) {
        guard let plan = shown else { return }
        var days = off
        if days.remove(day) == nil { days.insert(day) }
        leftOut = (plan.id, days)
    }

    /// A failed load keeps the card already shown.
    func load() async {
        guard let waiting = try? await deps.api.waitingWeek() else { return }
        plan = waiting
    }

    /// Discover's Plan my week. Ignored while one is running.
    func planMyWeek() {
        guard !isPlanning else { return }
        isPlanning = true
        Task {
            do {
                plan = try await deps.api.planWeek()
            } catch {
                deps.undo.offer("Chef couldn't plan a week right now. Try again in a bit.")
                // A request that timed out here may still have finished on the server.
                await load()
            }
            isPlanning = false
        }
    }

    /// Makes the week's list from the ticked dinners at once, with Undo and `open` on the banner. The
    /// made list joins Home's Lists, and its evenings fill as the new ideas save.
    func make(open: @escaping (ListID) -> Void) {
        guard let plan = shown, !isMaking else { return }
        let off = off
        // Sent only when some are left out, so all of them is the request it always was.
        let days = off.isEmpty ? nil : plan.meals.map(\.day).filter { !off.contains($0) }
        guard days?.isEmpty != true else { return }
        let chosen = plan.meals.filter { !off.contains($0.day) }
        isMaking = true
        Task {
            defer { isMaking = false }
            let made: MadeWeek
            do {
                made = try await deps.api.makeWeek(plan.id, days: days)
            } catch {
                deps.undo.offer("Couldn't make the list. Try again.")
                await load()
                return
            }
            if self.plan?.id == plan.id { self.plan = nil }
            // Only a new idea that went on the list is still on its way.
            let ideasComing = chosen.contains(where: \.isNew)
            deps.undo.offer(
                ideasComing ? "Made \(made.name). New ideas join it as they're ready." : "Made \(made.name).",
                undo: { [weak self] in self?.takeBack(made) },
                action: .init(label: "Open") { open(made.list) },
                lasting: .seconds(8))
            await deps.library.refresh()
            follow(made.list, evenings: chosen.filter(\.isNew).map(\.day))
        }
    }

    /// "Not this week": hides the card at once and, unless undone, tells the
    /// server, which learns nothing about taste from it.
    func skip() {
        guard let plan = shown else { return }
        skipped = plan.id
        deps.undo.offer("Skipped this week", undo: { [weak self] in
            self?.skipped = nil
        }, commit: { [weak self, api = deps.api] in
            Task {
                // Left hidden if the server cannot be told, as Discover's cards are.
                guard (try? await api.skipWeek(plan.id)) != nil, let self, self.plan?.id == plan.id else { return }
                self.plan = nil
            }
        })
    }

    private func takeBack(_ made: MadeWeek) {
        following?.cancel()
        Task {
            do throws(APIError) {
                try await deps.api.undoChefAction(made.undo)
            } catch {
                deps.undo.offer(
                    error == .rejected(409) ? "That list has changed since, so it was kept." : "Couldn't undo that. Try again.")
            }
            await deps.library.refresh()
            deps.library.list(made.list).sync(refresh: true)
            await load()
        }
    }

    /// Refreshes the list every `Chef.pollEvery` until each new idea's
    /// evening that was free when the list was made holds a meal, or until
    /// the server would have given up on their saves. A save that fails says
    /// nothing to the phone, so the time limit is what ends polling for it.
    /// An idea whose evening was taken goes on as an any-day meal and is not
    /// waited for.
    private func follow(_ list: ListID, evenings: [PlanDate]) {
        following?.cancel()
        guard !evenings.isEmpty else { return }
        following = Task { [deps] in
            let store = deps.library.list(list)
            await store.refresh()
            let free = {
                Set(store.replica.current?.days.filter { $0.plan.meal == nil }.map(\.date) ?? [])
            }
            let waiting = free().intersection(evenings)
            let deadline = deps.now() + Chef.giveUpAfter
            while !waiting.isDisjoint(with: free()), deps.now() < deadline, !store.isGone,
                  (try? await deps.pause(Chef.pollEvery)) != nil, !Task.isCancelled {
                let before = free()
                await store.refresh()
                // A recipe the library has not seen: Home names a list's meals from it.
                if free() != before { await deps.library.refresh() }
            }
        }
    }
}

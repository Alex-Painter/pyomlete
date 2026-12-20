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
    /// The week Chef's weekly run failed to plan, while it has no plan.
    private(set) var missed: PlanDate?
    private(set) var isMaking = false
    /// The evenings left out, for the plan they were chosen on: a new plan
    /// starts with every dinner ticked again.
    private var leftOut: (plan: WeekPlanID, days: Set<PlanDate>)?

    /// A made week's new ideas that haven't reached their list, as the server last said.
    private var allIdeas: [WeekIdea] = []
    /// Ideas Skip hid until the banner settles.
    private var skippedIdeas: Set<SuggestionID> = []

    @ObservationIgnored private let deps: ChefDependencies
    /// Refreshes the made list until its new ideas have landed on it.
    @ObservationIgnored private var following: Task<Void, Never>?
    /// Asks after the ideas again while one is saving.
    @ObservationIgnored private var watchingIdeas: Task<Void, Never>?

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
        if let waiting = try? await deps.api.waitingWeek() { plan = waiting }
        // A failed read keeps what is shown; null means no week was missed.
        do { missed = try await deps.api.missedWeek() } catch {}
    }

    /// Discover's Plan my week, or Plan it now for the week the weekly run
    /// missed, which plans that week. Ignored while one is running.
    func planMyWeek() {
        guard !isPlanning else { return }
        isPlanning = true
        let weekOf = missed
        Task {
            do {
                plan = try await deps.api.planWeek(weekOf: weekOf)
                missed = nil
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
            if ideasComing { await loadIdeas() }
        }
    }

    /// The ideas to show, all of them or one list's: saving with a spinner,
    /// or failed with Try again and Skip, rather than an evening left quietly empty.
    func ideas(on list: ListID? = nil) -> [WeekIdea] {
        allIdeas.filter { (list == nil || $0.list == list) && !skippedIdeas.contains($0.id) }
    }

    /// Reads the ideas, and keeps reading every `Chef.pollEvery` while one
    /// saves. An idea that leaves saving has landed or failed: its list is
    /// fetched again so a landed one shows on its evening. A failed read keeps what is shown.
    func loadIdeas() async {
        guard let ideas = try? await deps.api.weekIdeas() else { return }
        land(ideas)
        guard ideas.contains(where: { $0.status == .saving }), watchingIdeas == nil else { return }
        watchingIdeas = Task { [weak self, deps] in
            let deadline = deps.now() + Chef.giveUpAfter
            while let self, deps.now() < deadline, (try? await deps.pause(Chef.pollEvery)) != nil, !Task.isCancelled {
                guard let ideas = try? await deps.api.weekIdeas() else { continue }
                self.land(ideas)
                if !ideas.contains(where: { $0.status == .saving }) { break }
            }
            self?.watchingIdeas = nil
        }
    }

    private func land(_ ideas: [WeekIdea]) {
        let still = Set(ideas.filter { $0.status == .saving }.map(\.id))
        let landed = Set(allIdeas.filter { $0.status == .saving && !still.contains($0.id) }.map(\.list))
        allIdeas = ideas
        guard !landed.isEmpty else { return }
        Task { [deps] in
            for list in landed { deps.library.list(list).sync(refresh: true) }
            await deps.library.refresh()
        }
    }

    /// The same save a Discover card does, onto the idea's list and evening.
    func retry(_ idea: WeekIdea) {
        guard let index = allIdeas.firstIndex(where: { $0.id == idea.id }) else { return }
        allIdeas[index].status = .saving
        Task {
            do throws(APIError) {
                try await deps.api.saveSuggestion(idea.id, onto: idea.list)
            } catch {
                deps.undo.offer("Couldn't start saving \(idea.title). Try again.")
            }
            await loadIdeas()
        }
    }

    /// Hides the idea at once; unless undone, it is cleared, so a failed save
    /// says nothing about taste.
    func skip(_ idea: WeekIdea) {
        skippedIdeas.insert(idea.id)
        deps.undo.offer("Skipped \(idea.title)", undo: { [weak self] in
            self?.skippedIdeas.remove(idea.id)
        }, commit: { [weak self, api = deps.api] in
            Task {
                try? await api.clearSuggestion(idea.id)
                await self?.loadIdeas()
            }
        })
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
                Set(store.replica.current?.days.filter { !$0.plan.isPlanned }.map(\.date) ?? [])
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

import Foundation
import Testing
@testable import Omlete

@MainActor struct ChefWeekTests {
    private typealias Call = ScriptedTransport.Call

    /// What the server holds, which a test changes to play the new ideas landing.
    @MainActor private final class Server {
        var waiting: String? = ChefWeekTests.planJSON
        /// The made list's evenings, as `GET /api/lists/week` answers them: day of the month to recipe.
        var evenings: [Int: String] = [24: "curry", 25: "dal", 27: "stew"]
        /// `GET /api/weeks/ideas`; nil leaves it unanswered.
        var ideas: String?
        /// `GET /api/weeks/missed`; nil leaves it unanswered.
        var missed: String?
        var detail: String {
            let recipes = Set(evenings.values).sorted().map { "\"\($0)\"" }.joined(separator: ",")
            let days = (24...30).map { day in
                let recipe = evenings[day].map { "\"\($0)\"" } ?? "null"
                return #"{"date":"2026-10-\#(day)","recipe_id":\#(recipe),"status":"open"}"#
            }.joined(separator: ",")
            return #"{"id":"week","name":"Week of 24 Oct","recipes":[\#(recipes)],"items":[],"week_start":"2026-10-24","days":[\#(days)]}"#
        }
    }

    /// Out of day order, as nothing promises the server sends it in order.
    static let planJSON = """
        {"id":"plan","week_of":"2026-10-24","note":"A cosy week.","status":"new","list_id":null,"meals":[
        {"day":"2026-10-26","title":"Miso salmon","reason":"Something new to try.","recipe_id":null,"is_new":true,
         "image_url":null,"source_url":"https://example.com/miso"},
        {"day":"2026-10-24","title":"Curry","reason":"You rated it 5 stars.","recipe_id":"curry","is_new":false,
         "image_url":"https://example.com/curry.jpg","source_url":null},
        {"day":"2026-10-25","title":"Dal","reason":"Quick for a Sunday.","recipe_id":"dal","is_new":false,
         "image_url":null,"source_url":null},
        {"day":"2026-10-27","title":"Stew","reason":"Not had in a month.","recipe_id":"stew","is_new":false,
         "image_url":null,"source_url":null},
        {"day":"2026-10-29","title":"Bao","reason":"A Friday treat.","recipe_id":null,"is_new":true,
         "image_url":null,"source_url":"https://example.com/bao"}]}
        """

    private let phone = Phone()
    private let server = Server()
    private let make = Call(method: "POST", path: "/api/weeks/plan/make")
    private let undoMake = Call(method: "POST", path: "/api/chef/actions/act1/undo")
    private let skip = Call(method: "POST", path: "/api/weeks/plan/skip")
    private let getWeek = Call(method: "GET", path: "/api/weeks/current")
    private let getMadeList = Call(method: "GET", path: "/api/lists/week")
    private let getLists = Call(method: "GET", path: "/api/lists/")

    private var week: ChefWeek { phone.chef.week }

    init() {
        serverAnswers()
    }

    private func serverAnswers(_ override: @escaping (Call) -> ScriptedTransport.Reply? = { _ in nil }) {
        phone.serverAnswers { [server] call in
            if let reply = override(call) { return reply }
            switch call.description {
            case "GET /api/weeks/current": return .status(200, server.waiting ?? "null")
            case "POST /api/weeks/plan": return .status(200, Self.planJSON)
            case "POST /api/weeks/plan/make":
                return .status(200, #"{"list_id":"week","name":"Week of 24 Oct","undo":"act1"}"#)
            case "GET /api/lists/week": return .status(200, server.detail)
            case "GET /api/weeks/ideas": return server.ideas.map { .status(200, $0) }
            case "GET /api/weeks/missed": return server.missed.map { .status(200, $0) }
            case "GET /api/lists/": return .status(200, Phone.listsJSON)
            case "GET /api/recipes/", "GET /api/units", "GET /api/settings/categories": return .status(200, "[]")
            default: return nil
            }
        }
    }

    private func calls(_ call: Call) -> Int {
        phone.transport.calls.count(where: { $0 == call })
    }

    @Test func aWaitingPlanIsReadInDayOrderWithItsNewIdeasMarked() async {
        await week.load()

        let plan = try! #require(week.shown)
        #expect(plan.id == "plan")
        #expect(plan.weekOf == PlanDate(year: 2026, month: 10, day: 24))
        #expect(plan.note == "A cosy week.")
        #expect(plan.meals.map(\.title) == ["Curry", "Dal", "Miso salmon", "Stew", "Bao"])
        #expect(plan.meals.map(\.isNew) == [false, false, true, false, true])
        #expect(plan.meals[0].recipe == "curry")
        #expect(plan.meals[0].imageURL == URL(string: "https://example.com/curry.jpg"))
        #expect(plan.meals[0].reason == "You rated it 5 stars.")
    }

    @Test func noPlanWaitingShowsNoCardAndAFailedLoadKeepsTheCardShown() async {
        server.waiting = nil
        await week.load()
        #expect(week.shown == nil)

        server.waiting = Self.planJSON
        await week.load()
        phone.serverIsUnreachable()
        await week.load()
        #expect(week.shown?.id == "plan")
    }

    @Test func makeTheListHidesTheCardAndOffersUndoAndOpenWithTheListOnHome() async {
        await week.load()
        var opened: [ListID] = []

        week.make { opened.append($0) }
        await eventually { phone.undo.banner != nil }

        #expect(calls(make) == 1)
        #expect(week.shown == nil)
        let banner = try! #require(phone.undo.banner)
        #expect(banner.message == "Made Week of 24 Oct. New ideas join it as they're ready.")
        #expect(banner.canUndo)
        #expect(banner.action == "Open")
        // Nothing navigates by itself.
        #expect(opened.isEmpty)
        await eventually { calls(getLists) > 0 }
    }

    @Test func undoAsksChefToPutTheListBackAndTheCardReturns() async {
        await week.load()
        week.make { _ in }
        await eventually { phone.undo.banner?.canUndo == true }

        phone.undo.undoTapped()

        await eventually { week.shown?.id == "plan" }
        #expect(calls(undoMake) == 1)
        #expect(phone.undo.banner == nil)
    }

    @Test func anUndoRefusedBecauseTheListChangedSaysTheListWasKept() async {
        serverAnswers { [undoMake] call in call == undoMake ? .status(409, #"{"detail":"changed"}"#) : nil }
        await week.load()
        week.make { _ in }
        await eventually { phone.undo.banner?.canUndo == true }

        phone.undo.undoTapped()

        await eventually { phone.undo.banner?.message == "That list has changed since, so it was kept." }
    }

    @Test func openKeepsTheListAndGoesToIt() async {
        await week.load()
        var opened: [ListID] = []
        week.make { opened.append($0) }
        await eventually { phone.undo.banner?.action == "Open" }

        phone.undo.actionTapped()

        #expect(opened == ["week"])
        #expect(phone.undo.banner == nil)
        #expect(calls(undoMake) == 0)
    }

    @Test func aMakeThatFailsSaysSoAndKeepsTheCard() async {
        serverAnswers { [make] call in call == make ? .status(500) : nil }
        await week.load()

        week.make { _ in }

        await eventually { phone.undo.banner?.message == "Couldn't make the list. Try again." }
        #expect(week.shown?.id == "plan")
        #expect(!week.isMaking)
    }

    @Test func theMadeListIsRefreshedUntilItsNewIdeasHaveLandedThenLeftAlone() async {
        await week.load()
        week.make { _ in }
        await eventually { phone.ticker.isWaiting }

        phone.ticker.tick()
        await eventually { phone.ticker.isWaiting && calls(getMadeList) == 2 }

        // One idea has landed; the other evening is still free, so the list is looked at again.
        server.evenings[26] = "miso"
        phone.ticker.tick()
        await eventually { phone.ticker.isWaiting && calls(getMadeList) == 3 }

        server.evenings[29] = "bao"
        phone.ticker.tick()
        await eventually { phone.library.list("week").replica.current?.days.first { $0.date.day == 29 }?.plan == .meal("bao") }
        await eventually { !phone.ticker.isWaiting }
        let fetched = calls(getMadeList)

        phone.ticker.tick()
        #expect(calls(getMadeList) == fetched)
    }

    @Test func anIdeaWhoseEveningWasAlreadyTakenIsNotWaitedFor() async {
        server.evenings = [24: "curry", 25: "dal", 26: "pie", 27: "stew", 29: "soup"]
        await week.load()
        week.make { _ in }

        await eventually { calls(getMadeList) == 1 }
        // Long enough for a poll that should not start to reach its first wait.
        try? await Task.sleep(for: .milliseconds(100))
        #expect(!phone.ticker.isWaiting)
    }

    @Test func theMadeListIsLeftAloneOnceTheSavesWouldHaveEnded() async {
        await week.load()
        week.make { _ in }
        await eventually { phone.ticker.isWaiting }

        phone.now += Chef.giveUpAfter
        phone.ticker.tick()

        await eventually { !phone.ticker.isWaiting }
        #expect(calls(getMadeList) == 1)
    }

    @Test func aWeekTheWeeklyRunMissedIsPlannedForThatWeekByPlanItNow() async {
        server.waiting = nil
        server.missed = #"{"week_of":"2026-12-26"}"#
        await week.load()
        #expect(week.shown == nil)
        #expect(week.missed == PlanDate(iso: "2026-12-26"))

        week.planMyWeek()

        await eventually { week.shown != nil }
        let request = phone.transport.requests.last { $0.url?.path() == "/api/weeks/plan" }
        let body = request?.httpBody.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: String] }
        #expect(body?["week_of"] == "2026-12-26")
        #expect(week.missed == nil)
    }

    @Test func aMissedWeekGoesOnceTheServerSaysNoneAndAFailedReadKeepsIt() async {
        server.waiting = nil
        server.missed = #"{"week_of":"2026-12-26"}"#
        await week.load()

        server.missed = nil
        await week.load()
        #expect(week.missed == PlanDate(iso: "2026-12-26"))

        server.missed = "null"
        await week.load()
        #expect(week.missed == nil)
    }

    private static let savingIdea = #"{"id":"s1","title":"Miso salmon","day":"2026-10-26","list_id":"week","status":"saving"}"#
    private static let failedIdea = #"{"id":"s2","title":"Bao","day":"2026-10-29","list_id":"week","status":"failed"}"#
    private static let otherListIdea = #"{"id":"s3","title":"Pho","day":null,"list_id":"other","status":"failed"}"#

    @Test func aMadeWeeksIdeasAreReadAndShownForTheirList() async {
        server.ideas = "[\(Self.failedIdea),\(Self.otherListIdea)]"
        await week.loadIdeas()

        #expect(week.ideas().map(\.title) == ["Bao", "Pho"])
        #expect(week.ideas(on: "week") == [
            WeekIdea(id: "s2", title: "Bao", day: PlanDate(iso: "2026-10-29"), list: "week", status: .failed)])
    }

    @Test func whileAnIdeaSavesItIsAskedAfterAndItsListFetchedOnceItLands() async {
        server.ideas = "[\(Self.savingIdea)]"
        await week.loadIdeas()
        await eventually { phone.ticker.isWaiting }
        let fetched = calls(getMadeList)

        server.ideas = "[]"
        server.evenings[26] = "miso"
        phone.ticker.tick()

        await eventually { calls(getMadeList) > fetched }
        #expect(week.ideas().isEmpty)
        await eventually { !phone.ticker.isWaiting }
    }

    @Test func tryAgainSavesTheIdeaOntoItsListAndShowsItSaving() async {
        server.ideas = "[\(Self.failedIdea)]"
        await week.loadIdeas()

        week.retry(week.ideas()[0])

        #expect(week.ideas()[0].status == .saving)
        await eventually { calls(Call(method: "POST", path: "/api/suggestions/s2/save")) == 1 }
        let body = phone.transport.requests.last { $0.url?.path() == "/api/suggestions/s2/save" }?.httpBody
        #expect(body.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: String] }?["list_id"] == "week")
    }

    @Test func skipHidesTheIdeaWithUndoAndOnceSettledClearsIt() async {
        server.ideas = "[\(Self.failedIdea)]"
        await week.loadIdeas()

        week.skip(week.ideas()[0])
        #expect(week.ideas().isEmpty)
        #expect(phone.undo.banner?.message == "Skipped Bao")
        phone.undo.undoTapped()
        #expect(week.ideas().count == 1)

        week.skip(week.ideas()[0])
        phone.undo.commitNow()
        await eventually { calls(Call(method: "PATCH", path: "/api/suggestions/s2")) == 1 }
        let body = phone.transport.requests.last { $0.url?.path() == "/api/suggestions/s2" }?.httpBody
        #expect(body.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: String] }?["status"] == "cleared")
    }

    @Test func notThisWeekHidesTheCardAndUndoBringsItBackWithNothingSent() async {
        await week.load()

        week.skip()
        #expect(week.shown == nil)
        #expect(phone.undo.banner?.message == "Skipped this week")

        phone.undo.undoTapped()
        #expect(week.shown?.id == "plan")
        #expect(calls(skip) == 0)
    }

    @Test func aSettledNotThisWeekTellsTheServerAndALoadMeanwhileKeepsItHidden() async {
        await week.load()

        week.skip()
        await week.load()
        #expect(week.shown == nil)
        phone.undo.commitNow()

        await eventually { calls(skip) == 1 }
        server.waiting = nil
        await week.load()
        #expect(week.shown == nil)
    }

    @Test func planMyWeekIsOwnedByTheAppSoItFinishesWithNoScreenWaitingAndAsksOnce() async {
        server.waiting = nil
        phone.transport.holding = true

        week.planMyWeek()
        week.planMyWeek()
        #expect(week.isPlanning)
        await eventually { calls(Call(method: "POST", path: "/api/weeks/plan")) == 1 }
        let request = try! #require(phone.transport.requests.last { $0.url?.path() == "/api/weeks/plan" })
        #expect(request.timeoutInterval == APIClient.slowTimeout)

        phone.transport.release()

        await eventually { !week.isPlanning }
        #expect(week.shown?.id == "plan")
        #expect(calls(Call(method: "POST", path: "/api/weeks/plan")) == 1)
    }

    @Test func planMyWeekThatFailsSaysSoAndLooksAgainInCaseTheServerFinished() async {
        server.waiting = nil
        serverAnswers { call in call.description == "POST /api/weeks/plan" ? .status(500) : nil }

        week.planMyWeek()

        await eventually { !week.isPlanning }
        #expect(phone.undo.banner?.message == "Chef couldn't plan a week right now. Try again in a bit.")
        #expect(calls(getWeek) == 1)
        #expect(week.shown == nil)
    }

    // MARK: Choosing some of the week

    private func makeBodies() -> [[String: Any]] {
        zip(phone.transport.calls, phone.transport.bodies).filter { $0.0 == make }.map(\.1)
    }

    @Test func everyDinnerStartsTickedAndAllOfThemSendNoDays() async {
        await week.load()
        #expect(week.off.isEmpty)
        week.make { _ in }
        await eventually { calls(make) == 1 }
        #expect(makeBodies().first?["days"] == nil)
    }

    @Test func aDinnerLeftOutIsNotSentAndNoIdeaComingIsSaid() async {
        await week.load()
        week.toggle(PlanDate(year: 2026, month: 10, day: 26))
        week.toggle(PlanDate(year: 2026, month: 10, day: 29))
        week.make { _ in }
        await eventually { phone.undo.banner != nil }
        #expect(makeBodies().first?["days"] as? [String] == ["2026-10-24", "2026-10-25", "2026-10-27"])
        #expect(phone.undo.banner?.message == "Made Week of 24 Oct.")
    }

    @Test func aSecondTapPutsItBack() async {
        await week.load()
        let monday = PlanDate(year: 2026, month: 10, day: 26)
        week.toggle(monday)
        #expect(week.off == [monday])
        week.toggle(monday)
        #expect(week.off.isEmpty)
    }

    @Test func withNothingTickedThereIsNoListToMake() async {
        await week.load()
        for meal in week.shown!.meals { week.toggle(meal.day) }
        week.make { _ in }
        #expect(!week.isMaking)
        #expect(calls(make) == 0)
    }

    @Test func aNewPlanStartsWithEveryDinnerTickedAgain() async {
        await week.load()
        week.toggle(PlanDate(year: 2026, month: 10, day: 24))
        server.waiting = Self.planJSON.replacingOccurrences(of: #""id":"plan""#, with: #""id":"plan2""#)
        await week.load()
        #expect(week.shown?.id == "plan2")
        #expect(week.off.isEmpty)
    }
}

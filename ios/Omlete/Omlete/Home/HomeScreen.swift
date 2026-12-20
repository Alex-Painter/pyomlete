import SwiftUI

struct HomeScreen: View {
    @Environment(Library.self) private var library
    @Environment(Kitchen.self) private var kitchen
    @Environment(Chef.self) private var chef
    @Environment(AppNavigation.self) private var navigation

    @State private var renaming: ListSummary?
    @State private var isCreating = false
    @State private var actionFailure: APIError?

    var body: some View {
        let content = HomeContent(
            lists: library.rows, listsLoaded: library.hasLoaded, loadFailure: library.loadFailure,
            picks: chef.picks.shown, feedAnswered: chef.hasAnswered)
        List {
            if let actionFailure {
                Label(message(for: actionFailure), systemImage: "exclamationmark.triangle")
                    .foregroundStyle(.red)
                    .accessibilityIdentifier("home.actionError")
            }
            if case .sections(let lists, let picks) = content {
                // The current list leads, with its meals under it; a deleted one
                // hands over to the next while its Undo shows.
                let current = lists.first { $0.id == library.currentList?.id } ?? lists.first
                Section("Lists") {
                    if lists.isEmpty {
                        Label("\(HomeContent.noListsTitle). \(HomeContent.noListsInvitation)", systemImage: "calendar")
                            .foregroundStyle(.secondary)
                    }
                    if let current {
                        listRow(current, isCurrent: true)
                        currentMeals(current)
                    }
                }
                let others = lists.filter { $0.id != current?.id }
                if !others.isEmpty {
                    Section("Other lists") {
                        ForEach(others) { row in
                            listRow(row)
                        }
                    }
                }
                if !chef.week.ideas().isEmpty {
                    Section {
                        WeekIdeasView(scope: "home")
                    }
                }
                if let week = chef.week.shown {
                    Section {
                        WeekCard(plan: week, scope: "home")
                    }
                } else if chef.week.missed != nil {
                    Section {
                        PlanMyWeek(scope: "home")
                    }
                }
                if !picks.isEmpty {
                    picksSection(picks)
                }
            }
        }
        .accessibilityIdentifier("home.list")
        // A List with no rows draws white, not the grouped grey, behind the cover.
        .scrollContentBackground(.hidden)
        .background(Color(.systemGroupedBackground))
        .overlay { cover(for: content) }
        .contentMargins(.bottom, 72, for: .scrollContent)
        .undoBanner(isCovered: navigation.immersive != nil)
        .navigationTitle("Home")
        .toolbar {
            SettingsCog(tab: .home)
            ToolbarItem(placement: .primaryAction) {
                newListMenu
            }
            ToolbarItem(placement: .primaryAction) {
                Button {
                    create { try await library.planWeek(today: .today()) }
                } label: {
                    // A toolbar shows a Label as its icon alone, and this is the screen's main action.
                    HStack(spacing: 4) {
                        Image(systemName: "calendar.badge.plus")
                        Text("Plan a week")
                    }
                }
                .disabled(isCreating)
                .accessibilityIdentifier("home.planWeekButton")
            }
        }
        .refreshable { await refresh() }
        .task { await appear() }
        .sheet(item: $renaming) { row in
            RenameListSheet(name: row.name) { library.list(row.id).rename($0) }
        }
    }

    /// A list without planning a week: a plain shopping list, or a week up
    /// to two ahead of the one Plan a week opens. A week that already has a
    /// list opens it, so no week is ever made twice.
    private var newListMenu: some View {
        let today = PlanDate.today()
        let weekday = library.shopWeekday
        return Menu {
            Button {
                create { try await library.newList() }
            } label: {
                Label("Shopping list", systemImage: "list.bullet")
            }
            .accessibilityIdentifier("home.newList.plain")
            Section {
                ForEach(library.weeksAhead(today: today), id: \.start) { week in
                    Button {
                        create { try await library.planWeek(starting: week.start) }
                    } label: {
                        Label(
                            Week.choiceLabel(start: week.start, hasList: week.list != nil, today: today, weekday: weekday),
                            systemImage: "calendar")
                    }
                    .accessibilityIdentifier("home.newList.week.\(week.start.iso)")
                }
            }
        } label: {
            Label("New list", systemImage: "plus")
        }
        .disabled(isCreating)
        .accessibilityIdentifier("home.newListButton")
    }

    /// Home asks for the feed itself, so the picks do not wait for a visit to Discover.
    private func appear() async {
        async let ideas: Void = chef.loadIfNeeded()
        async let week: Void = chef.week.load()
        async let weekIdeas: Void = chef.week.loadIdeas()
        await library.refresh()
        _ = await (ideas, week, weekIdeas)
    }

    private func refresh() async {
        async let ideas: Bool = chef.load()
        async let week: Void = chef.week.load()
        async let weekIdeas: Void = chef.week.loadIdeas()
        await library.refresh()
        _ = await (ideas, week, weekIdeas)
    }

    @ViewBuilder private func cover(for content: HomeContent) -> some View {
        switch content {
        case .sections:
            EmptyView()
        case .noLists:
            ContentUnavailableView(
                HomeContent.noListsTitle, systemImage: "calendar", description: Text(HomeContent.noListsInvitation))
        case .unavailable(let failure):
            ContentUnavailableView {
                Label(message(for: failure), systemImage: failure == .unreachable ? "wifi.slash" : "exclamationmark.circle")
                    .font(.headline)
            } actions: {
                Button("Try again") {
                    Task { await library.refresh() }
                }
                .accessibilityIdentifier("home.retryButton")
            }
        case .loading:
            ProgressView()
        }
    }

    /// The current list's meals under it in the same card, each one tap from
    /// Cook, so opening the app to shop or to cook starts from one place.
    /// Warming them means that tap usually works with no signal.
    @ViewBuilder private func currentMeals(_ list: ListSummary) -> some View {
        if list.meals.isEmpty {
            Button {
                navigation.push(.plan(list.id), on: .home)
            } label: {
                Text("No meals on this list yet. Open it to add some, and they'll be here to cook.")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("home.currentList.noMeals")
        } else if let shelf = library.cookShelf, shelf.listID == list.id {
            ScrollView(.horizontal) {
                HStack(alignment: .top, spacing: 12) {
                    ForEach(shelf.meals) { meal in
                        Button {
                            navigation.startCooking(meal.id, from: shelf.listID)
                        } label: {
                            CookCard(meal: meal, cooked: shelf.cooked.contains(meal.id))
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Cook \(meal.title)")
                        .accessibilityValue(shelf.cooked.contains(meal.id) ? "Cooked" : "")
                        .accessibilityIdentifier("home.cookCard.\(meal.id.rawValue)")
                    }
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 12)
            }
            .scrollIndicators(.hidden)
            .listRowInsets(EdgeInsets())
            .task(id: shelf.meals.map(\.id)) {
                await kitchen.warm(shelf.meals.map(\.id))
            }
        }
    }

    /// New ideas find you without going looking. Every row leads to Discover,
    /// where a card can be saved, added to a list or turned down.
    private func picksSection(_ picks: [Suggestion]) -> some View {
        Section {
            ForEach(picks) { card in
                Button {
                    navigation.tab = .discover
                } label: {
                    PictureRow(picture: card.imageURL, title: card.title) {
                        if let reason = card.reason {
                            Text(reason)
                                .lineLimit(2)
                        }
                    } mark: {
                        Image(systemName: "chevron.right")
                            .font(.footnote.weight(.semibold))
                            .foregroundStyle(.tertiary)
                    }
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("home.pick.\(card.id.rawValue)")
            }
        } header: {
            HStack(spacing: 16) {
                IconHeader(title: "Chef's picks", systemImage: "sparkles")
                Spacer()
                Button("Clear") { chef.clear(.picks) }
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
                    .accessibilityIdentifier("home.picks.clearButton")
                Button("See all") { navigation.tab = .discover }
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
                    .accessibilityIdentifier("home.picks.seeAllButton")
            }
        }
    }

    /// A list's row. The current list's says Open list and leaves its meals
    /// to the cards under it; the others name their meals.
    private func listRow(_ row: ListSummary, isCurrent: Bool = false) -> some View {
        HStack(alignment: .top) {
            Button {
                navigation.push(.plan(row.id), on: .home)
            } label: {
                VStack(alignment: .leading, spacing: 6) {
                    Text(row.name)
                        .font(isCurrent ? .title3.weight(.semibold) : .headline)
                    Text(counts(for: row))
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                    if row.itemCount > 0 {
                        ProgressView(value: Double(row.checkedCount), total: Double(row.itemCount))
                    }
                    if isCurrent {
                        HStack(spacing: 2) {
                            Text("Open list")
                            Image(systemName: "chevron.right")
                        }
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(.secondary)
                        .padding(.top, 2)
                    } else if !row.meals.isEmpty {
                        Text(row.meals.map(\.title).joined(separator: " · "))
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                            .lineLimit(2)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("home.listRow.\(row.id.rawValue)")

            Menu {
                Button("Rename", systemImage: "pencil") { renaming = row }
                    .accessibilityIdentifier("home.renameAction")
                Button("Duplicate", systemImage: "doc.on.doc") {
                    create { try await library.duplicate(row.id) }
                }
                .accessibilityIdentifier("home.duplicateAction")
                Button("Delete list", systemImage: "trash", role: .destructive) { library.delete(row.id) }
                    .accessibilityIdentifier("home.deleteAction")
            } label: {
                Image(systemName: "ellipsis")
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.borderless)
            .accessibilityLabel("More for \(row.name)")
            .accessibilityIdentifier("home.listActions.\(row.id.rawValue)")
        }
        .swipeActions(edge: .trailing) {
            Button("Delete", systemImage: "trash", role: .destructive) { library.delete(row.id) }
        }
    }

    private func counts(for row: ListSummary) -> String {
        var parts = [
            "\(row.meals.count) meal\(row.meals.count == 1 ? "" : "s")",
            "\(row.itemCount - row.checkedCount) to get",
        ]
        if row.checkedCount > 0 { parts.append("\(row.checkedCount) got") }
        return parts.joined(separator: " · ")
    }

    private func message(for failure: APIError) -> String {
        failure == .unreachable ? "Couldn't reach Omlete. Check your connection." : "Something went wrong loading this."
    }

    private func create(_ make: @escaping () async throws -> ListID) {
        isCreating = true
        actionFailure = nil
        Task {
            defer { isCreating = false }
            do {
                navigation.push(.plan(try await make()), on: .home)
            } catch {
                actionFailure = error as? APIError ?? .undecodable
            }
        }
    }
}

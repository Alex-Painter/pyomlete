import SwiftUI

/// Chef's week: five dinners on one card, three of yours and two new ideas,
/// each on its evening with a line of why. Every dinner starts ticked; one
/// tap leaves it out and its evening stays open. Nothing changes until Make the
/// list, which puts the ticked ones on at once with Undo and Open, and never navigates by
/// itself. Not this week hides the card and teaches Chef nothing. On Home and
/// Discover; `scope` names the screen in each control's identifier.
struct WeekCard: View {
    let plan: WeekPlan
    let scope: String

    @Environment(Chef.self) private var chef
    @Environment(AppNavigation.self) private var navigation
    @Environment(Notifications.self) private var notifications

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                IconHeader(title: "Your week from \(plan.weekOf.longDate)", systemImage: "sparkles")
                    .font(.headline)
                Text(plan.note)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
            ForEach(plan.meals) { meal in
                let chosen = !chef.week.off.contains(meal.day)
                Button {
                    chef.week.toggle(meal.day)
                } label: {
                    HStack(spacing: 10) {
                        Image(systemName: chosen ? "checkmark.circle.fill" : "circle")
                            .font(.title3)
                            .foregroundStyle(chosen ? Color.accentColor : .secondary)
                        Text(meal.day.dayShort)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.secondary)
                            .frame(width: 36, alignment: .leading)
                        PictureRow(picture: meal.imageURL, title: meal.title) {
                            Text(meal.reason)
                                .lineLimit(2)
                        } mark: {
                            if meal.isNew {
                                Text("New")
                                    .font(.caption.weight(.medium))
                                    .padding(.horizontal, 6)
                                    .padding(.vertical, 2)
                                    .background(.fill.tertiary, in: Capsule())
                                    .fixedSize()
                            }
                        }
                        .opacity(chosen ? 1 : 0.5)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("\(meal.day.dayLong): \(meal.title)")
                .accessibilityValue(meal.reason)
                .accessibilityAddTraits(chosen ? [.isToggle, .isSelected] : .isToggle)
                .accessibilityIdentifier("\(scope).week.meal.\(meal.day.iso)")
            }
            let off = chef.week.off
            if !off.isEmpty {
                // On its own line: a phone has no room beside the buttons.
                let chosen = plan.meals.count { !off.contains($0.day) }
                Text(chosen == 0 ? "Tick a dinner to make the list" : "\(chosen) of \(plan.meals.count) dinners")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, alignment: .trailing)
                    .accessibilityIdentifier("\(scope).week.chosenCount")
            }
            HStack {
                Spacer()
                Button("Not this week") { chef.week.skip() }
                    .fixedSize()
                    .buttonStyle(.bordered)
                    .accessibilityIdentifier("\(scope).week.skipButton")
                Button {
                    // Open goes to the list on whichever tab is showing when it is tapped.
                    chef.week.make { [navigation] in navigation.push(.plan($0), on: navigation.tab) }
                } label: {
                    HStack(spacing: 6) {
                        if chef.week.isMaking { ProgressView() }
                        Text("Make the list")
                    }
                    .fixedSize()
                }
                .buttonStyle(.borderedProminent)
                .disabled(plan.meals.allSatisfy { chef.week.off.contains($0.day) })
                .accessibilityIdentifier("\(scope).week.makeButton")
            }
            .disabled(chef.week.isMaking)
        }
        .padding(.vertical, 4)
        // The first week card is when "Your week is ready" would help, so permission is asked then.
        .task { await notifications.askIfNeeded() }
    }
}

/// Discover's offer to plan a week, shown while none is waiting. When the
/// weekly run failed to plan a week, it says so and plans that week, on Home too.
struct PlanMyWeek: View {
    @Environment(Chef.self) private var chef
    var scope = "discover"

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: "calendar.badge.plus")
                .font(.title2)
                .foregroundStyle(.secondary)
                .accessibilityHidden(true)
            Text(
                chef.week.isPlanning
                    ? "Chef is planning your week. This takes a minute."
                    : chef.week.missed.map { "Chef couldn't plan your week from \($0.longDate) on its own." }
                        ?? "Let Chef plan five dinners for this week: three you love and two new ones."
            )
            .accessibilityIdentifier("\(scope).week.planNote")
            .font(.subheadline)
            .foregroundStyle(.secondary)
            .frame(maxWidth: .infinity, alignment: .leading)
            Button {
                chef.week.planMyWeek()
            } label: {
                HStack(spacing: 6) {
                    if chef.week.isPlanning { ProgressView() }
                    Text(chef.week.missed == nil ? "Plan my week" : "Plan it now")
                }
                .fixedSize()
            }
            .buttonStyle(.bordered)
            .disabled(chef.week.isPlanning)
            .accessibilityIdentifier("\(scope).week.planButton")
        }
        .padding(16)
        .overlay(RoundedRectangle(cornerRadius: 16).strokeBorder(.separator, style: StrokeStyle(lineWidth: 1, dash: [5])))
    }
}

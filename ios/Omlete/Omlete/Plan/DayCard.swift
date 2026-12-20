import SwiftUI

/// The selected evening: its meal with its Cooked tick, Cook, Swap and Clear,
/// an open evening with a one-tap Out, or Out with Plan anyway. Nothing else
/// here changes when the meal is cooked.
///
/// With the calendar on, the card says what it shows for the evening, and only
/// suggests: an open evening you're busy on offers Out or Plan anyway, and a
/// part-busy one ranks quick dinners first without turning Quick night on.
struct DayCard: View {
    let day: PlanDay
    /// The planned meal, known by its title at least.
    let meal: RecipeSummary?
    let cooked: Bool
    let onCooked: (Bool) -> Void
    let onOpen: (RecipeID) -> Void
    let onCook: (RecipeID) -> Void
    let onSwap: () -> Void
    let onClear: () -> Void
    /// Note down a dinner that isn't a recipe; blank clears the day.
    let onTypeMeal: (String) -> Void
    let onOut: (Bool) -> Void
    var evening: CalendarDays.Evening? = nil
    /// Plan anyway was tapped on this busy evening.
    var planAnyway = false
    var onPlanAnyway: () -> Void = {}

    private var busy: CalendarDays.Evening? { evening?.isBusy == true ? evening : nil }

    private var calendarNote: String? {
        if case .quick(let reason) = evening, day.plan != .out {
            return "\(reason) on your calendar, so quick dinners come first"
        }
        if let reason = busy?.reason, day.plan.isPlanned || planAnyway {
            return "\(reason) on your calendar"
        }
        return nil
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let calendarNote {
                Label(calendarNote, systemImage: "calendar.badge.clock")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .accessibilityIdentifier("plan.day.calendarNote")
            }
            if day.plan == .open, let reason = busy?.reason, !planAnyway {
                busyEvening(reason)
            } else {
                card
            }
        }
    }

    private func busyEvening(_ reason: String) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Label {
                VStack(alignment: .leading, spacing: 2) {
                    Text(reason).fontWeight(.medium)
                    Text("From your calendar. Out this evening?").foregroundStyle(.secondary)
                }
            } icon: {
                Image(systemName: "calendar.badge.minus").foregroundStyle(.secondary)
            }
            .font(.subheadline)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("plan.day.calendarBusy")
            HStack(spacing: 8) {
                Button { onOut(true) } label: { actionLabel("Out", systemImage: "moon") }
                    .buttonStyle(.borderedProminent)
                    .accessibilityIdentifier("plan.day.calendarOutButton")
                Button(action: onPlanAnyway) { actionLabel("Plan anyway", systemImage: "fork.knife") }
                    .buttonStyle(.bordered)
                    .accessibilityIdentifier("plan.day.calendarPlanAnywayButton")
            }
        }
        .padding(12)
        .overlay {
            RoundedRectangle(cornerRadius: 12)
                .strokeBorder(.quaternary, style: StrokeStyle(lineWidth: 2, dash: [6, 4]))
        }
    }

    @ViewBuilder private var card: some View {
        switch day.plan {
        case .meal(let recipe):
            VStack(alignment: .leading, spacing: 12) {
                HStack(spacing: 8) {
                    Button {
                        onOpen(recipe)
                    } label: {
                        PictureRow(picture: meal?.imageURL, title: meal?.title ?? "Meal") {
                            HStack(spacing: 10) {
                                if let minutes = meal?.totalMinutes {
                                    Label(formatMinutes(minutes), systemImage: "clock")
                                }
                                if let rating = meal?.rating {
                                    Label("\(rating)", systemImage: "star.fill")
                                        .accessibilityLabel("\(rating) star\(rating == 1 ? "" : "s")")
                                }
                            }
                            .labelStyle(.captionLabel)
                        } mark: {
                            EmptyView()
                        }
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("plan.day.openRecipeButton")
                    CookedToggle(cooked: cooked, title: meal?.title ?? "Meal", identifier: "plan.day.cookedButton", onChange: onCooked)
                }

                HStack(spacing: 8) {
                    Button { onCook(recipe) } label: { actionLabel("Cook", systemImage: "frying.pan") }
                        .buttonStyle(.borderedProminent)
                        .accessibilityIdentifier("plan.day.cookButton")
                    Button(action: onSwap) { actionLabel("Swap", systemImage: "arrow.left.arrow.right") }
                        .buttonStyle(.bordered)
                        .accessibilityIdentifier("plan.day.swapButton")
                    Button(action: onClear) { actionLabel("Clear", systemImage: "xmark") }
                        .buttonStyle(.bordered)
                        .accessibilityIdentifier("plan.day.clearButton")
                }
            }

        case .open:
            HStack(spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Nothing planned yet")
                        .fontWeight(.medium)
                    MealTextField(
                        initial: "", label: "Type a meal for \(day.date.dayLong)",
                        placeholder: "Type a meal, or pick below", identifier: "plan.day.typeMealField",
                        onSave: onTypeMeal)
                    .id(day.date)
                }
                .font(.subheadline)
                .frame(maxWidth: .infinity, minHeight: 56, alignment: .leading)
                .padding(.horizontal, 12)
                .overlay {
                    RoundedRectangle(cornerRadius: 12)
                        .strokeBorder(.quaternary, style: StrokeStyle(lineWidth: 2, dash: [6, 4]))
                }
                Button("Out", systemImage: "moon") { onOut(true) }
                    .buttonStyle(.bordered)
                    .frame(minHeight: 56)
                    .accessibilityLabel("Out on \(day.date.dayLong)")
                    .accessibilityIdentifier("plan.day.outButton")
            }

        case .typed(let text):
            TypedMeal(day: day, text: text, onSave: onTypeMeal, onRemove: onClear, actionLabel: { actionLabel($0, systemImage: $1) })
                .id(day.date)

        case .out:
            HStack(spacing: 12) {
                Image(systemName: "moon.fill")
                    .foregroundStyle(.secondary)
                VStack(alignment: .leading, spacing: 2) {
                    Text("Out this evening")
                        .fontWeight(.medium)
                    Text("No dinner to plan.")
                        .foregroundStyle(.secondary)
                }
                .font(.subheadline)
                .frame(maxWidth: .infinity, alignment: .leading)
                Button("Plan anyway") { onOut(false) }
                    .buttonStyle(.bordered)
                    .accessibilityIdentifier("plan.day.planAnywayButton")
            }
            .frame(minHeight: 56)
        }
    }

    private func actionLabel(_ title: String, systemImage: String) -> some View {
        Label(title, systemImage: systemImage)
            .font(.subheadline.weight(.semibold))
            .frame(maxWidth: .infinity, minHeight: 36)
    }
}

/// A dinner noted down that isn't a recipe, like "Leftovers" or "At Mum's".
/// It stands in the day like a meal, with nothing to cook here and nothing on
/// the list. Edit changes the words in place; a recipe picked below replaces it.
private struct TypedMeal<ActionLabel: View>: View {
    let day: PlanDay
    let text: String
    let onSave: (String) -> Void
    let onRemove: () -> Void
    let actionLabel: (String, String) -> ActionLabel
    @State private var editing = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                Image(systemName: "note.text")
                    .font(.title2)
                    .foregroundStyle(.secondary)
                    .frame(width: 56, height: 56)
                    .background(Color(.tertiarySystemFill), in: RoundedRectangle(cornerRadius: 12))
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    if editing {
                        MealTextField(
                            initial: text, label: "Edit the meal for \(day.date.dayLong)",
                            placeholder: "What's for dinner?", identifier: "plan.day.editMealField", focused: true,
                            onSave: { editing = false; onSave($0) }, onCancel: { editing = false })
                        .fontWeight(.semibold)
                    } else {
                        Text(text)
                            .fontWeight(.semibold)
                            .lineLimit(2)
                            .accessibilityIdentifier("plan.day.typedMeal")
                    }
                    Text("Not a recipe, so nothing goes on the list.")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            HStack(spacing: 8) {
                Button { editing = true } label: { actionLabel("Edit", "pencil") }
                    .buttonStyle(.bordered)
                    .accessibilityLabel("Edit \(day.date.dayLong)'s meal")
                    .accessibilityIdentifier("plan.day.editMealButton")
                Button(action: onRemove) { actionLabel("Remove", "xmark") }
                    .buttonStyle(.bordered)
                    .accessibilityIdentifier("plan.day.removeMealButton")
            }
        }
    }
}

/// One line to type a meal into. Return or leaving the field saves, so a
/// typed meal is never lost to a missed button.
private struct MealTextField: View {
    let initial: String
    let label: String
    let placeholder: String
    let identifier: String
    var focused = false
    let onSave: (String) -> Void
    var onCancel: () -> Void = {}

    @State private var value = ""
    @FocusState private var isFocused: Bool

    var body: some View {
        TextField(placeholder, text: $value)
            .focused($isFocused)
            .submitLabel(.done)
            .autocorrectionDisabled(false)
            .onSubmit(save)
            .onChange(of: isFocused) { _, now in if !now { save() } }
            .onChange(of: value) { _, now in
                if now.count > DayPlan.typedMax { value = String(now.prefix(DayPlan.typedMax)) }
            }
            .onAppear {
                value = initial
                // Only when the person asked to edit, never on its own.
                if focused { isFocused = true }
            }
            .accessibilityLabel(label)
            .accessibilityIdentifier(identifier)
    }

    private func save() {
        guard value.trimmingCharacters(in: .whitespaces) != initial.trimmingCharacters(in: .whitespaces) else {
            onCancel()
            return
        }
        let text = value
        // The empty slot stays until the day updates, so don't save twice.
        if initial.isEmpty { value = "" }
        onSave(text)
    }
}

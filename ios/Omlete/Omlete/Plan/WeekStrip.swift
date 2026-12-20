import SwiftUI

/// The week at a glance: one button per evening, today marked, with a dot for
/// a meal, a ring for an evening still to plan and a moon for Out. With the
/// calendar on, an open evening it says you're out shows a calendar mark.
struct WeekStrip: View {
    let days: [PlanDay]
    let selected: PlanDate
    let today: PlanDate
    let title: (RecipeID) -> String?
    /// What the calendar says about each evening, when it is on.
    var evenings: [PlanDate: CalendarDays.Evening] = [:]
    let onSelect: (PlanDate) -> Void
    /// A planned evening, held and dragged onto another.
    var onMove: ((_ from: PlanDate, _ to: PlanDate) -> Void)? = nil

    /// The planned evening held, and the one under the finger, while a meal is dragged.
    @State private var lifted: PlanDate?
    @State private var hovered: PlanDate?

    var body: some View {
        HStack(spacing: 4) {
            ForEach(days) { day in
                let isSelected = day.date == selected
                Button {
                    onSelect(day.date)
                } label: {
                    VStack(spacing: 3) {
                        Text(day.date == today ? "Today" : day.date.dayShort)
                            .font(.caption2)
                            .fontWeight(day.date == today ? .bold : .regular)
                            .foregroundStyle(day.date == today ? .primary : .secondary)
                        Text("\(day.date.day)")
                            .font(.body.weight(.semibold))
                        mark(day)
                            .frame(height: 10)
                    }
                    .frame(maxWidth: .infinity, minHeight: 60)
                    .background {
                        if isSelected {
                            RoundedRectangle(cornerRadius: 12)
                                .fill(Color(.secondarySystemGroupedBackground))
                                .stroke(Color.accentColor, lineWidth: 2)
                        }
                    }
                    .overlay {
                        if lifted != nil, hovered == day.date, lifted != day.date {
                            RoundedRectangle(cornerRadius: 12)
                                .stroke(Color.accentColor, style: StrokeStyle(lineWidth: 2, dash: [4, 3]))
                        }
                    }
                    .scaleEffect(lifted == day.date ? 1.12 : 1)
                    .opacity(lifted == day.date ? 0.6 : 1)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(describe(day))
                .accessibilityAddTraits(isSelected ? .isSelected : [])
                .accessibilityActions { moveActions(day) }
                .accessibilityIdentifier("plan.day.\(day.date.iso)")
            }
        }
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { stripWidth = $0 }
        .simultaneousGesture(moveGesture, isEnabled: onMove != nil)
        .animation(.snappy(duration: 0.2), value: lifted)
        .sensoryFeedback(.impact(weight: .light), trigger: lifted) { _, now in now != nil }
    }

    @State private var stripWidth: CGFloat = 0

    /// The evening under a point of the strip: seven equal columns.
    private func day(at x: CGFloat) -> PlanDate? {
        guard stripWidth > 0, !days.isEmpty else { return nil }
        let column = Int((x / stripWidth * CGFloat(days.count)).rounded(.down))
        return days[min(max(column, 0), days.count - 1)].date
    }

    /// Hold a planned evening for a moment, then drag it along the strip: a
    /// tap still selects, and the hold keeps a swipe from picking anything up.
    private var moveGesture: some Gesture {
        LongPressGesture(minimumDuration: 0.3)
            .sequenced(before: DragGesture(minimumDistance: 0))
            .onChanged { value in
                guard case .second(true, let drag) = value, let drag else { return }
                if lifted == nil {
                    guard let from = day(at: drag.startLocation.x),
                          days.first(where: { $0.date == from })?.plan.isPlanned == true
                    else { return }
                    lifted = from
                }
                hovered = day(at: drag.location.x)
            }
            .onEnded { value in
                defer { (lifted, hovered) = (nil, nil) }
                guard case .second(true, let drag) = value, let drag, let from = lifted,
                      let to = day(at: drag.location.x), to != from
                else { return }
                onMove?(from, to)
            }
    }

    /// VoiceOver's way to drag: "Move to Wednesday" for each other evening.
    @ViewBuilder private func moveActions(_ day: PlanDay) -> some View {
        if let onMove, day.plan.isPlanned {
            ForEach(days.filter { $0.date != day.date }) { other in
                Button("Move to \(other.date.dayLong)") { onMove(day.date, other.date) }
            }
        }
    }

    @ViewBuilder private func mark(_ day: PlanDay) -> some View {
        switch day.plan {
        case .meal, .typed:
            Circle().fill(.yellow).frame(width: 8, height: 8)
        case .open where evenings[day.date]?.isBusy == true:
            Image(systemName: "calendar.badge.minus")
                .font(.system(size: 9))
                .foregroundStyle(.secondary)
        case .open:
            Circle().stroke(.secondary).frame(width: 8, height: 8)
        case .out:
            Image(systemName: "moon.fill")
                .font(.system(size: 9))
                .foregroundStyle(.secondary)
        }
    }

    private func describe(_ day: PlanDay) -> String {
        let when = "\(day.date == today ? "Today, " : "")\(day.date.dayLong) \(day.date.longDate)"
        let what = switch day.plan {
        case .meal(let recipe): title(recipe) ?? "meal planned"
        case .typed(let text): text
        case .open: "nothing planned"
        case .out: "out"
        }
        let calendar = day.plan == .out ? nil : evenings[day.date]?.reason
        return "\(when), \(what)\(calendar.map { ", calendar: \($0)" } ?? "")"
    }
}


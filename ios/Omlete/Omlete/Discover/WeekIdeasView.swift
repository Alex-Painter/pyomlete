import SwiftUI

/// The new ideas from Chef's week that haven't reached their list yet. Make
/// the list has gone by the time one saves, so a failure shows here, with Try
/// again and Skip, rather than leaving an evening quietly empty (the web's
/// `WeekIdeas`). Rows for a List section; with `list`, only that list's ideas.
struct WeekIdeasView: View {
    @Environment(Chef.self) private var chef
    var list: ListID? = nil
    let scope: String

    var body: some View {
        ForEach(chef.week.ideas(on: list)) { idea in
            row(idea)
        }
    }

    @ViewBuilder private func row(_ idea: WeekIdea) -> some View {
        let when = idea.day.map { " for \($0.dayLong)" } ?? ""
        switch idea.status {
        case .saving:
            HStack(spacing: 12) {
                ProgressView()
                Text("Saving **\(idea.title)**\(when). It joins the list when it's ready.")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("\(scope).weekIdea.\(idea.id.rawValue)")
        case .failed:
            VStack(alignment: .leading, spacing: 10) {
                Label {
                    Text("Chef couldn't save **\(idea.title)**\(when).")
                } icon: {
                    Image(systemName: "exclamationmark.circle").foregroundStyle(.secondary)
                }
                .font(.subheadline)
                .accessibilityIdentifier("\(scope).weekIdea.\(idea.id.rawValue)")
                HStack(spacing: 8) {
                    Spacer()
                    Button("Skip") { chef.week.skip(idea) }
                        .buttonStyle(.borderless)
                        .accessibilityIdentifier("\(scope).weekIdea.skipButton.\(idea.id.rawValue)")
                    Button("Try again") { chef.week.retry(idea) }
                        .buttonStyle(.bordered)
                        .accessibilityIdentifier("\(scope).weekIdea.retryButton.\(idea.id.rawValue)")
                }
            }
        }
    }
}

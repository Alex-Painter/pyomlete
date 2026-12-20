import Foundation

/// Plan draws a list's aisles as one run of rows, each aisle's name above its
/// items, so a row dragged in one aisle can carry on into another (the web's
/// `moveToCategory`). A drop in its own aisle reorders it; a drop in another
/// takes that aisle and lands where it was dropped; a drop just under an
/// aisle's name puts it first there.
nonisolated enum ListLayoutRow: Identifiable, Equatable, Sendable {
    case aisle(ListLayout.Aisle)
    /// An item, with whether it starts or ends its aisle, so its card is
    /// redrawn when a drag changes that.
    case item(ListItem, first: Bool, last: Bool)

    var id: String {
        switch self {
        case .aisle(let aisle): "aisle." + aisle.name
        case .item(let item, _, _): "item." + item.id.rawValue
        }
    }
}

nonisolated enum AisleDrag: Equatable, Sendable {
    /// The aisle's items in their new order.
    case reorder(category: String, itemIDs: [ItemID])
    /// The item takes `category`, then that aisle's items take this order.
    case move(ListItem, category: String, aisle: String, itemIDs: [ItemID])
}

nonisolated extension ListLayout {
    var rows: [ListLayoutRow] {
        aisles.flatMap { aisle in
            [.aisle(aisle)] + aisle.items.enumerated().map { index, item in
                .item(item, first: index == 0, last: index == aisle.items.count - 1)
            }
        }
    }

    /// What a drag of `rows` reported in `onMove`'s shape does. Nil when the
    /// row lands where it was, or what moved is not one item.
    func drag(moving offsets: IndexSet, to destination: Int) -> AisleDrag? {
        let before = rows
        guard offsets.count == 1, let from = offsets.first, case .item(let item, _, _) = before[from] else { return nil }
        let after = before.moving(offsets, to: destination)
        guard let landed = after.firstIndex(where: { $0.id == before[from].id }) else { return nil }
        // The aisle whose name is nearest above it; above every name, the first aisle.
        let header = after[..<landed].lastIndex { if case .aisle = $0 { true } else { false } }
        let aisleIndex = header.map { index in
            after[...index].reduce(0) { count, row in if case .aisle = row { count + 1 } else { count } } - 1
        } ?? 0
        let target = aisles[aisleIndex]
        let ids: [ItemID]
        if let header {
            ids = after[(header + 1)...].prefix { if case .item = $0 { true } else { false } }
                .compactMap { if case .item(let row, _, _) = $0 { row.id } else { nil } }
        } else {
            ids = [item.id] + target.items.map(\.id).filter { $0 != item.id }
        }
        let category = target.items.first?.category ?? target.name
        if target.items.contains(where: { $0.id == item.id }) {
            guard ids != target.items.map(\.id) else { return nil }
            return .reorder(category: category, itemIDs: ids)
        }
        return .move(item, category: category, aisle: target.name, itemIDs: ids)
    }
}

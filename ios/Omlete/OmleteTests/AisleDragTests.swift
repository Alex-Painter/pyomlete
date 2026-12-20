import Foundation
import Testing
@testable import Omlete

struct AisleDragTests {
    private func item(_ id: String, _ category: String) -> ListItem {
        ListItem(id: ItemID(id), name: id, amount: nil, unit: nil, category: category, checked: false, sources: [])
    }

    /// Rows: 0 Bakery, 1 bread, 2 rolls, 3 Dairy, 4 eggs, 5 milk.
    private var layout: ListLayout {
        let list = ListDetail(
            id: "L", name: "L", recipes: [],
            items: [item("bread", "Bakery"), item("rolls", "Bakery"), item("eggs", "Dairy"), item("milk", "Dairy")])
        return ListLayout(list, aisleOrder: ["Bakery", "Dairy"])
    }

    @Test func rowsAreEachAislesNameThenItsItems() {
        #expect(layout.rows.map(\.id) == ["aisle.Bakery", "item.bread", "item.rolls", "aisle.Dairy", "item.eggs", "item.milk"])
    }

    @Test func aDropInItsOwnAisleReorders() {
        #expect(layout.drag(moving: [2], to: 1) == .reorder(category: "Bakery", itemIDs: ["rolls", "bread"]))
        #expect(layout.drag(moving: [1], to: 2) == nil)
    }

    @Test func aDropInAnotherAisleTakesThatAisleWhereItLands() {
        // bread between eggs and milk.
        #expect(layout.drag(moving: [1], to: 5) == .move(item("bread", "Bakery"), category: "Dairy", aisle: "Dairy", itemIDs: ["eggs", "bread", "milk"]))
        // milk to the end of Bakery, just above Dairy's name.
        #expect(layout.drag(moving: [5], to: 3) == .move(item("milk", "Dairy"), category: "Bakery", aisle: "Bakery", itemIDs: ["bread", "rolls", "milk"]))
    }

    @Test func aDropJustUnderAnAislesNamePutsItFirstThere() {
        #expect(layout.drag(moving: [1], to: 4) == .move(item("bread", "Bakery"), category: "Dairy", aisle: "Dairy", itemIDs: ["bread", "eggs", "milk"]))
        // Above every name: first in the first aisle.
        #expect(layout.drag(moving: [5], to: 0) == .move(item("milk", "Dairy"), category: "Bakery", aisle: "Bakery", itemIDs: ["milk", "bread", "rolls"]))
    }

    @Test func anAislesNameDoesNotMove() {
        #expect(layout.drag(moving: [3], to: 0) == nil)
    }
}

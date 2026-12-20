# iOS parity

Every web change is ported to the iOS app (see the parity rule in `docs/DESIGN.md` and `AGENTS.md`). This table lists each web change since the last full catch-up, the iOS PR or commit that ports it and where it stands. Add a row when a web change lands on `main` (by PR number, or commit since changes go straight to `main`); update it when the port lands.

States: **to port**, **porting** (iOS PR open), **done**, **not needed** (nothing on iOS to change, with the reason).

| Web change | Web PR | iOS PR | State | Notes |
|---|---|---|---|---|
| Week view on Plan (Phase 1) | #98 | #121, #122 | done | |
| Cooked tick on a list's meals | #118 | #130 | done | |
| New list: a plain list or a week ahead | #139 | #139 | done | Open nit: a plain list's Meals section says "Pick this week's meals" |
| Recipe tags (base, main, mood, cuisine, traits) | #131 | | not needed | Server only; iOS reads the tags for the fit score below |
| Fit score: each evening ranked, top three, reasons, Quick night, Planning the week in Settings | #132 | #151 | done | P2-IOS in the plan-the-week build plan; shared cases in `docs/fixtures/fit-score-cases.json` |
| Narrow it down (Help me choose) | #133 | #152 | done | P3-IOS; shared cases in `docs/fixtures/narrow-cases.json`. Builds on the fit score |
| Calendar on the week: busy, part-busy and free evenings, Settings | #134, #135 | #153 | done | P4-IOS reads the phone's calendar with EventKit instead of Google sign-in. Needs `NSCalendarsFullAccessUsageDescription` in Info.plist, which only Alex adds |
| Link import and weekly plan fixes on the new keys and models | #137 | | not needed | Server only |
| Every Claude call on the 5.5 family | #140 | | not needed | Server only |
| Recipe tool loops capped | #141 | | not needed | Server only |
| PostHog for errors and product events | #138, #144 | | not needed for now | The server sends iOS's errors and events already. Crash and screen events from the app itself need the PostHog iOS package, a dependency only Alex adds in Xcode |
| Open link on the recipe or list Chef makes | #145 | #150 | done | Chef chat's change rows get Open beside Undo |
| Generate image for a recipe, and photos served by the API | #146 | #149 | done | `image_url` can now be a path (`/api/recipe-images/{id}`) that must be resolved against the API, as the web's `mediaUrl()` does, or the photo doesn't show on iOS |
| Web photo import fix, HEIC converted on the server | #147 | | not needed | The web fix is to the browser's file input; the server conversion covers iOS uploads too |
| Past chats in Chef, kept on the server | (this PR) | | to port | The server already keeps iOS chats; the port is the Past chats list and reopening (`GET /api/chef/chats`, `GET /api/chef/chats/{id}`). iOS work is on hold |
| Recipe photos show the finished dish, prompted from the method | #154 | | not needed | Server only: the prompt is built in `server/services/images.py`; iOS calls the same `POST /recipes/{id}/image` |
| Resizable Chef sidebar on wide windows | #156 | | not needed | Web sidebar only; iOS has the sheet |
| Desktop pages use the screen's width | #157 | | not needed | Desktop web only: phone layouts are unchanged. The iOS app runs on iPad too (device family 1,2), where SwiftUI fills the width with no cap; giving iPad the same two-column library and aisles is an iPad layout job of its own, not a port of this change |
| The meal library on a list remembers its sort | #159 | #160 | porting | Keep the sort per library kind (a week's evening, a plain list) in `UserDefaults`, the defaults Best for this day and Not had lately unchanged, and a stored sort the library doesn't offer ignored |
| Choose some of Chef's week: each dinner ticked by default, one tap leaves it out, Make the list sends `days` | #161 | | to port | Port `WeekCard.swift`: a tick per row (accessibility label "Monday: Tofu Katsu Curry"), the "2 of 4 dinners" line and "Tick a dinner to make the list", Make the list off with none ticked, `days` in the make request only when some are left out, and "New ideas join it as they're ready" only when a new idea was ticked. The server change is shared |
| Quick delete: a bin button on each Plan list row, Got it rows included, in place of the chevron | #164 | | to port | Port the list row in Plan: a trailing button with a `trash` symbol, accessibility label "Delete <item name>", that deletes through the same path as the swipe and shows the Undo banner "Removed <item name>". Remove the chevron there; a tap on the row still opens the edit sheet. Shop rows unchanged |
| Home: the current list and its meals in one card, other lists under "Other lists" | #162 | | to port | `HomeScreen.swift`: fold the Cook from section into the current list's row, the list above a sideways row of meals as on the phone web, then "Other lists". Keep the meal cards' accessibility labels ("Cook Tofu katsu curry, cooked"). iPad can put the meals beside the list |
| Drag a week's meals between days: onto an open day it moves, onto a planned day the two swap, with Undo | #163 | | to port | Port to the week's day strip on iOS: a long press picks up a planned day (`.draggable`/`.dropDestination`, or a long-press gesture), dropping on another day sends two `PUT /lists/{id}/days/{date}` writes (the moved meal with status open, the old day with the other meal or null), and the Undo toast says "Moved {title} to {Weekday}" or "Swapped {Weekday} and {Weekday}". Library rows drop onto strip days too. Quick night stays with each day. No server change |
| Drag a list item into another aisle: it takes that aisle and lands where dropped, with Undo | #165 | | to port | Port the Plan list's aisles on iOS: dragging a row past its aisle moves it into the aisle under the finger, sends `PATCH /lists/{id}/items/{itemId}` with the new `category` then `PUT /lists/{id}/items/reorder` for that aisle, both through the offline queue, and shows "Moved {item} to {aisle}" with Undo. Alex asked for the web first (20 Dec 2026) |
| Week view and sheet layout fixes: Items lines up with the day cards, day titles clamp at three lines, focus rings not clipped in sheets | (pushed to main, 20 Dec 2026) | | not needed | Web CSS only (sticky offset, line clamp padding, scroll box padding). SwiftUI draws these natively and has none of the three faults |

"""Omlete's MCP tools: everything a person can do in the web and iOS apps, for another agent.

Each tool is one thing a person does in the app, named for that, and made of
requests to the routes the apps call (mcp_server/api.py). tests/test_mcp_parity.py
fails when a route has no tool here, so a new feature in the apps can't be
missing from MCP without someone deciding it should be.
"""

import asyncio
import base64
import binascii
import json
import logging
import time
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.fastmcp.utilities.types import Image
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from lib.types import IngredientRecipe, SuggestionCreate
from mcp_server import api

INSTRUCTIONS = """\
Omlete helps a household eat better with less effort: it turns recipes into \
shopping lists that are easy to edit, suggests new meals from their taste, and \
walks them through cooking. These tools do everything the Omlete web and iOS \
apps do, on the same data the household sees there, so a change you make shows \
up in their apps straight away.

How Omlete is organised:
- Recipes: the household's saved recipes. Make one from a description \
(create_recipe_from_description), a web page (import_recipe_from_link) or photos \
of a cookbook page (create_recipe_from_photos).
- Lists: shopping lists. A list holds meals (recipes whose ingredients are on it) \
and items, each filed in an aisle; the household walks the shop in their aisle \
order. A week list also has seven days, each with a dinner: a recipe, a typed \
meal like "Leftovers", or eating out (plan_day). The newest list is the current one.
- Chef: Omlete's own cooking agent. It proposes a week of dinners each week \
(get_week_plan, plan_week, make_week_list), fills Discover with ideas \
(list_suggestions, refresh_suggestions), remembers the household's tastes \
(list_preferences, remember_preference) and can be talked to (ask_chef).
- Shop and Cook: ticking items off in the shop is tick_items; after cooking, \
log_meal records the dinner and its rating, which Chef learns from.

Ways of working that match the apps:
- Changes apply at once and the apps never ask "are you sure?". To take a \
change back, do the opposite (add back what you removed). make_week_list and \
changes ask_chef makes answer an `undo` id for undo_change.
- A few can't be taken back: delete_recipe, delete_list, skip_week and \
disconnect_calendar (the apps hold these behind a few seconds of Undo; your call \
is final). Only do them when the household asked for exactly that.
- Start with get_home for what's going on now. Ids come from the list and \
get tools; dates are ISO (2026-12-23).
- Never suggest or add something the household said never to: check \
list_preferences before suggesting meals.
- Talk about food groups and variety, never calories.
"""

# FastMCP sets up logging for the whole process when it is built (an INFO
# Rich handler on the root logger). The API keeps its own logging, so what
# the root logger had is put back once the server exists.
_root = logging.getLogger()
_root_handlers, _root_level = list(_root.handlers), _root.level
mcp = FastMCP(
    name="Omlete",
    instructions=INSTRUCTIONS,
    website_url="https://github.com/Alex-Painter/pyomlete",
    # Each call stands alone, so any instance behind Railway's proxy can answer it.
    stateless_http=True,
    json_response=True,
    # Up to six photos of up to 5 MB each, base64 encoded, for one recipe.
    max_request_body_size=48 * 1024 * 1024,
    # The SDK turns on a Host check for servers it thinks run on localhost,
    # which refuses the API's real domain. The token is what guards /mcp.
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)
_root.handlers[:] = _root_handlers
_root.setLevel(_root_level)

# What each tool does to the household's data, for clients that ask before acting.
READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
CHANGE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
ADD = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
REMOVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
# Reaches beyond Omlete: a model, a web page, an image service or Google.
MAKE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True)

Id = Annotated[str, Field(description="An id from a list or get tool")]
Stars = Annotated[int, Field(ge=1, le=5, description="1 to 5 stars")]
Weekday = Annotated[int, Field(ge=0, le=6, description="0 is Monday, 6 is Sunday")]
WaitSeconds = Annotated[
    int,
    Field(
        ge=0,
        le=240,
        description="How long to wait for the recipe before answering with a job_key to check later",
    ),
]

# Long enough for most recipes, short enough for clients that give up on a call after a minute.
DEFAULT_WAIT = 45
POLL_EVERY = 2


def _deadline(wait_seconds: int) -> float:
    return time.monotonic() + wait_seconds


# --- Home ---


@mcp.tool(annotations=READ)
async def get_home() -> dict[str, Any]:
    """What's going on now, as Home shows it: the lists (newest first, the first is the current one), the week Chef proposes, its ideas still being saved, and Chef's latest ideas."""
    lists, plan, missed, ideas, suggestions = await asyncio.gather(
        api.get("/lists/"),
        api.get("/weeks/current"),
        api.get("/weeks/missed"),
        api.get("/weeks/ideas"),
        api.get("/suggestions/"),
    )
    return {
        "lists": lists[:5],
        "more_lists": max(0, len(lists) - 5),
        "chefs_week": plan,
        "missed_week_of": missed["week_of"] if missed else None,
        "week_ideas_not_saved": ideas,
        "chefs_picks": [s for s in suggestions if s["status"] == "new"][:8],
    }


# --- Recipes ---


def _recipe_row(r: dict) -> dict[str, Any]:
    return {
        "id": r["id"],
        "title": r["title"],
        "rating": r["rating"],
        "total_minutes": r["total_minutes"],
        "servings": r["servings"],
        "cuisine": r["cuisine"],
        "last_planned_on": r["last_planned_on"],
        "source_name": r["source_name"],
    }


@mcp.tool(annotations=READ)
async def list_recipes(
    query: Annotated[
        str | None, Field(description="Only recipes whose title or ingredients contain this")
    ] = None,
    max_minutes: Annotated[int | None, Field(ge=1, description="Only recipes this quick or quicker")] = None,
    min_rating: Annotated[int | None, Field(ge=1, le=5)] = None,
    limit: Annotated[int, Field(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    """The household's saved recipes, newest first, as the Recipes library shows them."""
    found = await api.get("/recipes/")
    if query:
        q = query.casefold()
        found = [
            r
            for r in found
            if q in r["title"].casefold() or any(q in n.casefold() for n in r["ingredient_names"])
        ]
    if max_minutes is not None:
        found = [r for r in found if r["total_minutes"] and r["total_minutes"] <= max_minutes]
    if min_rating is not None:
        found = [r for r in found if (r["rating"] or 0) >= min_rating]
    return {"total": len(found), "recipes": [_recipe_row(r) for r in found[:limit]]}


def _recipe_out(r: dict) -> dict[str, Any]:
    """A recipe as an agent needs it: each ingredient carries the index the ingredient tools take."""
    keep = (
        "id", "title", "rating", "servings", "prep_minutes", "cook_minutes", "total_minutes",
        "description", "cuisine", "source_url", "source_name", "image_url", "tags", "nutrition",
        "instructions", "created_at",
    )
    out = {k: r.get(k) for k in keep}
    out["id"] = r.get("_id") or r.get("id")
    out["ingredients"] = [
        {"index": n, **{k: v for k, v in i.items() if v is not None}}
        for n, i in enumerate(r.get("ingredients", []))
    ]
    return out


@mcp.tool(annotations=READ)
async def get_recipe(recipe_id: Id) -> dict[str, Any]:
    """One recipe in full: ingredients (each with the index set_ingredient_on_lists takes), method, timings, rating, and its food groups."""
    return _recipe_out(await api.get(f"/recipes/{recipe_id}"))


@mcp.tool(annotations=READ, structured_output=False)
async def get_recipe_photo(recipe_id: Id) -> Image | str:
    """The recipe's photo, to look at. Says so when it has none."""
    recipe = await api.get(f"/recipes/{recipe_id}")
    url = recipe.get("image_url")
    if not url:
        return f"{recipe['title']} has no photo. generate_recipe_photo can make one."
    if not url.startswith("/api/recipe-images/"):
        return f"{recipe['title']}'s photo is on its source page: {url}"
    response = await api.raw("GET", url.removeprefix("/api"))
    if response.status_code != 200:
        raise ToolError(f"Couldn't fetch the photo ({response.status_code})")
    kind = response.headers.get("content-type", "image/jpeg").split("/")[-1]
    return Image(data=response.content, format=kind)


async def _job_answer(job: dict) -> dict[str, Any]:
    """How a recipe job stands, with the recipe once it is made."""
    if job["status"] in ("saved", "already_imported"):
        recipe = _recipe_out(await api.get(f"/recipes/{job['recipe_id']}"))
        said = "Saved" if job["status"] == "saved" else "Already in their recipes"
        return {"status": job["status"], "done": f"{said}: {recipe['title']}", "recipe": recipe}
    if job["status"] == "failed":
        why = {
            "link_blocked": "Omlete can't open that link (it isn't a public web page).",
            "no_recipe_on_page": "There's no recipe on that page.",
            "site_did_not_respond": "The site didn't answer. Try again later.",
        }.get(job["failure"], "The recipe couldn't be made. Try again.")
        raise ToolError(why)
    return {
        "status": "working",
        "job_key": job["key"],
        "next": "Still being made. Call check_recipe_job with this job_key in a little while.",
    }


async def _wait_for_job(key: str, wait_seconds: int) -> dict[str, Any]:
    until = _deadline(wait_seconds)
    job = await api.get(f"/recipe-jobs/{key}")
    while job["status"] == "working" and time.monotonic() < until:
        await asyncio.sleep(POLL_EVERY)
        job = await api.get(f"/recipe-jobs/{key}")
    return await _job_answer(job)


async def _start_job(kind: str, wait_seconds: int, **request) -> dict[str, Any]:
    # The key is minted here, as the iOS app mints it: the job runs on in the
    # server whatever happens to this call, and the key finds it again.
    key = str(uuid4())
    await api.call("PUT", f"/recipe-jobs/{key}/{kind}", **request)
    return await _wait_for_job(key, wait_seconds)


@mcp.tool(annotations=MAKE)
async def create_recipe_from_description(
    description: Annotated[
        str, Field(min_length=1, description='What to make, e.g. "a quick weeknight dal for four"')
    ],
    wait_seconds: WaitSeconds = DEFAULT_WAIT,
) -> dict[str, Any]:
    """Write and save a new recipe from a description, as Create > Describe does. Takes up to a minute or two."""
    return await _start_job("describe", wait_seconds, json={"prompt": description})


@mcp.tool(annotations=MAKE)
async def import_recipe_from_link(
    url: Annotated[str, Field(description="A web page with a recipe on it")],
    changes: Annotated[
        str | None, Field(description='Adapt it on the way in, e.g. "make it vegetarian"')
    ] = None,
    wait_seconds: WaitSeconds = DEFAULT_WAIT,
) -> dict[str, Any]:
    """Save the recipe on a web page, as Create > Link does. A page already saved answers with the recipe it made."""
    return await _start_job("link", wait_seconds, json={"url": url, "changes": changes})


class Photo(BaseModel):
    data: str = Field(description="The image file, base64 encoded")
    media_type: str | None = Field(
        default=None, description="image/jpeg, image/png, image/webp, image/gif or image/heic"
    )


@mcp.tool(annotations=MAKE)
async def create_recipe_from_photos(
    photos: Annotated[
        list[Photo],
        Field(min_length=1, max_length=6, description="Photos of one recipe, such as a cookbook spread"),
    ],
    wait_seconds: WaitSeconds = DEFAULT_WAIT,
) -> dict[str, Any]:
    """Read one recipe from photos and save it, as Create > Photos does. Up to six photos of up to 5 MB each."""
    files = []
    for n, photo in enumerate(photos):
        try:
            data = base64.b64decode(photo.data.split(",", 1)[-1], validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ToolError(f"Photo {n + 1} isn't valid base64") from exc
        files.append(("files", (f"photo-{n + 1}", data, photo.media_type or "application/octet-stream")))
    return await _start_job("photos", wait_seconds, files=files)


@mcp.tool(annotations=READ)
async def check_recipe_job(
    job_key: Annotated[str, Field(description="The job_key a recipe tool answered with")],
    wait_seconds: WaitSeconds = 0,
) -> dict[str, Any]:
    """How a recipe still being made stands, with the recipe once it is saved."""
    try:
        key = str(UUID(job_key))
    except ValueError as exc:
        raise ToolError("That isn't a job_key from a recipe tool") from exc
    return await _wait_for_job(key, wait_seconds)


@mcp.tool(annotations=CHANGE)
async def update_recipe(
    recipe_id: Id,
    title: str | None = None,
    instructions: Annotated[
        list[str] | None, Field(description="The whole method, one step each; replaces the steps")
    ] = None,
    ingredients: Annotated[
        list[IngredientRecipe] | None,
        Field(
            description="The whole ingredient list; replaces it. Rewrite `instructions` with it so the "
            "method uses exactly these ingredients and amounts."
        ),
    ] = None,
) -> dict[str, Any]:
    """Edit a recipe, as its Edit screen does. Anything left out stays as it is."""
    current = await api.get(f"/recipes/{recipe_id}")
    body = {
        "title": title if title is not None else current["title"],
        "instructions": instructions if instructions is not None else current["instructions"],
        "ingredients": (
            [i.model_dump() for i in ingredients] if ingredients is not None else current["ingredients"]
        ),
    }
    return _recipe_out(await api.put(f"/recipes/{recipe_id}", body))


@mcp.tool(annotations=CHANGE)
async def rate_recipe(recipe_id: Id, stars: Stars) -> dict[str, Any]:
    """Rate a recipe. Chef suggests more like the ones rated well."""
    return await api.patch(f"/recipes/{recipe_id}/rating", {"rating": stars})


@mcp.tool(annotations=REMOVE)
async def delete_recipe(recipe_id: Id) -> dict[str, Any]:
    """Delete a recipe from their recipes. Days it was planned on are cleared; lists keep the items it already put on them."""
    recipe = await api.get(f"/recipes/{recipe_id}")
    await api.delete(f"/recipes/{recipe_id}")
    return {"done": f"Deleted {recipe['title']}", "deleted": _recipe_out(recipe)}


@mcp.tool(annotations=CHANGE)
async def set_ingredient_on_lists(
    recipe_id: Id,
    ingredient_index: Annotated[int, Field(ge=0, description="The ingredient's index from get_recipe")],
    on_lists: Annotated[bool, Field(description="false for things they always have, like salt")],
) -> dict[str, Any]:
    """Choose whether one of a recipe's ingredients goes on shopping lists."""
    return await api.patch(
        f"/recipes/{recipe_id}/ingredients/{ingredient_index}/exclude", {"excluded": not on_lists}
    )


@mcp.tool(annotations=MAKE)
async def generate_recipe_photo(recipe_id: Id) -> dict[str, Any]:
    """Make a lifelike photo of the finished dish and make it the recipe's picture, replacing any it had. Each costs money: only when asked. If your call times out, get_recipe_photo shows whether it landed before you try again."""
    return await api.post(f"/recipes/{recipe_id}/image")


@mcp.tool(annotations=READ)
async def list_units() -> dict[str, Any]:
    """The units Omlete knows for amounts, for writing ingredients and items."""
    return {"units": await api.get("/units")}


# --- Lists ---


@mcp.tool(annotations=READ)
async def list_lists() -> dict[str, Any]:
    """Every shopping list, newest first (the first is the current one), with its meals, counts and week."""
    return {"lists": await api.get("/lists/")}


async def _list_out(lst: dict) -> dict[str, Any]:
    """A list as an agent needs it: its meals by title, and items grouped by aisle in shop order."""
    ids = set(lst.get("recipes", [])) | {d["recipe_id"] for d in lst.get("days", []) if d.get("recipe_id")}
    found, aisles = await asyncio.gather(
        asyncio.gather(*(api.raw("GET", f"/recipes/{rid}") for rid in ids)),
        api.get("/settings/categories"),
    )
    titles = {}
    for response in found:
        if response.status_code == 200:
            r = response.json()
            titles[r.get("_id") or r.get("id")] = r["title"]
    order = {a["name"]: a["order"] for a in aisles}
    by_aisle: dict[str, list] = {}
    for item in lst["items"]:
        by_aisle.setdefault(item["category"], []).append(
            {
                "id": item["id"],
                "name": item["name"],
                "amount": item.get("amount"),
                "unit": item.get("unit"),
                "checked": item.get("checked", False),
                "from_meals": [titles.get(s["recipe_id"], "a meal") for s in item.get("sources", []) if s.get("recipe_id")],
            }
        )
    return {
        "id": lst["id"],
        "name": lst["name"],
        "created_at": lst.get("created_at"),
        "week_start": lst.get("week_start"),
        "days": [
            {
                "date": d["date"],
                "recipe_id": d.get("recipe_id"),
                "recipe": titles.get(d.get("recipe_id")) if d.get("recipe_id") else None,
                "meal_text": d.get("meal_text"),
                "eating_out": d.get("status") == "out",
                "quick": d.get("quick", False),
            }
            for d in lst.get("days", [])
        ],
        "meals": [
            {"recipe_id": rid, "title": titles.get(rid, "(deleted recipe)"), "cooked": rid in lst.get("cooked", [])}
            for rid in lst.get("recipes", [])
        ],
        "aisles": [
            {"aisle": name, "items": items}
            for name, items in sorted(by_aisle.items(), key=lambda kv: order.get(kv[0], len(order)))
        ],
        "item_count": len(lst["items"]),
        "checked_count": sum(1 for i in lst["items"] if i.get("checked")),
    }


@mcp.tool(annotations=READ)
async def get_list(list_id: Id) -> dict[str, Any]:
    """One list in full: its days, its meals and every item, by aisle in the order they walk the shop."""
    return await _list_out(await api.get(f"/lists/{list_id}"))


@mcp.tool(annotations=ADD)
async def create_list(
    name: Annotated[str | None, Field(description="Left out, it is named for today")] = None,
    week_start: Annotated[
        date | None, Field(description="Make it a week list: seven days from this date, each with a dinner")
    ] = None,
) -> dict[str, Any]:
    """Start a new, empty list, as New list on Home does: a plain list, or with week_start a week."""
    created = await api.post("/lists/", {"week_start": week_start.isoformat() if week_start else None})
    if name:
        await api.patch(f"/lists/{created['id']}", {"name": name})
    return await _list_out(await api.get(f"/lists/{created['id']}"))


@mcp.tool(annotations=CHANGE)
async def rename_list(list_id: Id, name: Annotated[str, Field(min_length=1)]) -> dict[str, Any]:
    """Rename a list."""
    lst = await api.patch(f"/lists/{list_id}", {"name": name})
    return {"id": lst["id"], "name": lst["name"]}


@mcp.tool(annotations=REMOVE)
async def delete_list(list_id: Id) -> dict[str, Any]:
    """Delete a list, as the bin on a Plan list row does."""
    lst = await api.get(f"/lists/{list_id}")
    await api.delete(f"/lists/{list_id}")
    return {"done": f"Deleted {lst['name']}"}


@mcp.tool(annotations=ADD)
async def duplicate_list(list_id: Id) -> dict[str, Any]:
    """Copy a list into a new one named for today, with everything unticked and nothing cooked."""
    copy = await api.post(f"/lists/{list_id}/duplicate")
    return await _list_out(await api.get(f"/lists/{copy['id']}"))


@mcp.tool(annotations=CHANGE)
async def add_meal_to_list(list_id: Id, recipe_id: Id) -> dict[str, Any]:
    """Put a recipe on a list: its ingredients join the items, merged with any already there."""
    return await _list_out(await api.post(f"/lists/{list_id}/recipes", {"recipe_id": recipe_id}))


@mcp.tool(annotations=REMOVE)
async def remove_meal_from_list(list_id: Id, recipe_id: Id) -> dict[str, Any]:
    """Take a meal off a list, with the items only it put there."""
    return await _list_out(await api.delete(f"/lists/{list_id}/recipes/{recipe_id}"))


@mcp.tool(annotations=CHANGE)
async def set_meal_cooked(list_id: Id, recipe_id: Id, cooked: bool = True) -> dict[str, Any]:
    """Tick a meal on a list as cooked, or untick it. To record the dinner for Chef too, use log_meal."""
    lst = await api.put(f"/lists/{list_id}/recipes/{recipe_id}/cooked", {"cooked": cooked})
    return {"list_id": lst["id"], "cooked_recipe_ids": lst["cooked"]}


@mcp.tool(annotations=CHANGE)
async def plan_day(
    list_id: Id,
    day: Annotated[date, Field(description="A date in the list's week")],
    recipe_id: Annotated[
        str | None, Field(description="The dinner to cook; its ingredients go on the list")
    ] = None,
    meal_text: Annotated[
        str | None,
        Field(max_length=120, description='A dinner that isn\'t a recipe, e.g. "Leftovers"; nothing goes on the list'),
    ] = None,
    clear: Annotated[
        bool, Field(description="Empty the day; its recipe stays on the list as an any-day meal")
    ] = False,
    eating_out: Annotated[
        bool | None, Field(description="true: no cooking that night; false: back in. Keeps the day's dinner")
    ] = None,
    quick: Annotated[
        bool | None, Field(description="A busy night that needs something quick, or not. Keeps the day's dinner")
    ] = None,
) -> dict[str, Any]:
    """Set one day of a week list, as tapping a day does. Give one dinner (recipe_id, meal_text, or clear), and/or mark the night eating_out or quick."""
    dinner = [n for n, v in (("recipe_id", recipe_id), ("meal_text", meal_text), ("clear", clear)) if v]
    if len(dinner) > 1:
        raise ToolError(f"A day takes one of recipe_id, meal_text or clear, not {' and '.join(dinner)}")
    if dinner and eating_out:
        raise ToolError("A night out has no dinner: give eating_out or a dinner, not both")
    if not dinner and eating_out is None and quick is None:
        raise ToolError("Say what to plan: recipe_id, meal_text, clear, eating_out or quick")
    path = f"/lists/{list_id}/days/{day.isoformat()}"
    body: dict[str, Any]
    if dinner:
        body = {"recipe_id": recipe_id, "status": "open", "meal_text": meal_text}
    else:
        # Out, back in or quick, as the app's toggles do: the day keeps its dinner.
        days = (await api.get(f"/lists/{list_id}")).get("days", [])
        current = next((d for d in days if d["date"] == day.isoformat()), None)
        if current is None:
            raise ToolError("That date isn't in this list's week")
        status = current.get("status", "open") if eating_out is None else ("out" if eating_out else "open")
        body = {"recipe_id": current.get("recipe_id"), "status": status}
    if quick is not None:
        body["quick"] = quick
    return await _list_out(await api.put(path, body))


class NewItem(BaseModel):
    id: str | None = Field(
        default=None,
        description="Your own id for it, so sending the same item again after a timeout adds it once",
    )
    name: str = Field(min_length=1)
    amount: float | None = None
    unit: str | None = None
    aisle: str | None = Field(
        default=None, description="One of their aisles (get_settings); left out, Omlete files it for you"
    )


@mcp.tool(annotations=ADD)
async def add_items(
    list_id: Id, items: Annotated[list[NewItem], Field(min_length=1, max_length=100)]
) -> dict[str, Any]:
    """Add things to a list, as Quick add does. Each is filed in its aisle unless you name one."""
    await api.get(f"/lists/{list_id}")  # a wrong id is refused before any filing
    filing = asyncio.Semaphore(8)

    async def aisle_for(item: NewItem) -> str:
        if item.aisle:
            return item.aisle
        async with filing:
            return (await api.post("/categorize", {"name": item.name}))["category"]

    # Filed side by side; added one at a time, since each add rewrites the list.
    aisles = await asyncio.gather(*(aisle_for(i) for i in items))
    added = []
    for item, aisle in zip(items, aisles):
        added.append(
            await api.post(
                f"/lists/{list_id}/items",
                {
                    "id": item.id or str(uuid4()),
                    "name": item.name,
                    "amount": item.amount,
                    "unit": item.unit,
                    "category": aisle,
                },
            )
        )
    return {
        "added": [
            {"id": i["id"], "name": i["name"], "amount": i.get("amount"), "unit": i.get("unit"), "aisle": i["category"]}
            for i in added
        ]
    }


@mcp.tool(annotations=READ)
async def suggest_aisle(name: Annotated[str, Field(min_length=1)]) -> dict[str, Any]:
    """Which of their aisles an item belongs in, as Omlete files it."""
    return {"aisle": (await api.post("/categorize", {"name": name}))["category"]}


@mcp.tool(annotations=CHANGE)
async def update_item(
    list_id: Id,
    item_id: Id,
    name: str | None = None,
    amount: float | None = None,
    unit: str | None = None,
    aisle: Annotated[str | None, Field(description="Move it to this aisle, one of get_settings' aisles")] = None,
    checked: Annotated[bool | None, Field(description="Ticked off in the shop")] = None,
    clear: Annotated[
        list[Literal["amount", "unit"]] | None, Field(description="Remove the item's amount or unit")
    ] = None,
) -> dict[str, Any]:
    """Change an item on a list, as its sheet does. Only what you give changes."""
    body: dict[str, Any] = {}
    for field, value in (("name", name), ("amount", amount), ("unit", unit), ("category", aisle), ("checked", checked)):
        if value is not None:
            body[field] = value
    for field in clear or []:
        body[field] = None
    if not body:
        raise ToolError("Say what to change")
    item = await api.patch(f"/lists/{list_id}/items/{item_id}", body)
    return {k: item.get(k) for k in ("id", "name", "amount", "unit", "category", "checked")}


@mcp.tool(annotations=CHANGE)
async def tick_items(
    list_id: Id,
    item_ids: Annotated[list[str], Field(min_length=1)],
    checked: Annotated[bool, Field(description="false unticks them")] = True,
) -> dict[str, Any]:
    """Tick items off in the shop, or untick them, as Shop does."""
    lst = await api.get(f"/lists/{list_id}")
    known = {i["id"] for i in lst["items"]}
    missing = [i for i in item_ids if i not in known]
    if missing:
        raise ToolError(f"Not on this list, so nothing was ticked: {', '.join(missing)}")
    for item_id in item_ids:
        await api.patch(f"/lists/{list_id}/items/{item_id}", {"checked": checked})
    lst = await api.get(f"/lists/{list_id}")
    left = [i["name"] for i in lst["items"] if not i.get("checked")]
    return {"ticked" if checked else "unticked": len(item_ids), "still_to_get": left}


@mcp.tool(annotations=REMOVE)
async def remove_item(list_id: Id, item_id: Id) -> dict[str, Any]:
    """Take one item off a list."""
    lst = await api.get(f"/lists/{list_id}")
    item = next((i for i in lst["items"] if i["id"] == item_id), None)
    await api.delete(f"/lists/{list_id}/items/{item_id}")
    return {"done": f"Removed {item['name'] if item else 'the item'}", "removed": item}


@mcp.tool(annotations=CHANGE)
async def reorder_items(
    list_id: Id,
    aisle: str,
    item_ids: Annotated[list[str], Field(description="The aisle's items in their new order")],
) -> dict[str, Any]:
    """Put the items in one aisle of a list in this order, as dragging them does."""
    await api.put(f"/lists/{list_id}/items/reorder", {"category": aisle, "item_ids": item_ids})
    return await _list_out(await api.get(f"/lists/{list_id}"))


# --- Chef's week ---


@mcp.tool(annotations=READ)
async def get_week_plan() -> dict[str, Any]:
    """The week of dinners Chef proposes, waiting for a yes, as its card on Home shows it. Also the week the weekly run missed, and new ideas from a made week that are still saving or failed."""
    plan, missed, ideas = await asyncio.gather(
        api.get("/weeks/current"), api.get("/weeks/missed"), api.get("/weeks/ideas")
    )
    return {
        "plan": plan,
        "missed_week_of": missed["week_of"] if missed else None,
        "ideas_not_saved": ideas,
    }


@mcp.tool(annotations=MAKE)
async def plan_week(
    fresh: Annotated[bool, Field(description="Plan again even though a plan is waiting")] = False,
    week_of: Annotated[date | None, Field(description="A given week, such as one the weekly run missed")] = None,
) -> dict[str, Any]:
    """Ask Chef for a week of dinners: some of their recipes and some new ideas. Nothing goes on a list until make_week_list. Takes a minute or so; if your call times out, get_week_plan shows the plan once it is ready, so don't ask again with fresh."""
    body = {"fresh": fresh, "week_of": week_of.isoformat() if week_of else None}
    return await api.post("/weeks/plan", body)


@mcp.tool(annotations=ADD)
async def make_week_list(
    plan_id: Id,
    days: Annotated[
        list[date] | None, Field(description="Only these evenings' dinners; left out, all of them")
    ] = None,
) -> dict[str, Any]:
    """Make the week's shopping list from Chef's plan, as Make the list does. New ideas become recipes in the background. Answers an `undo` id."""
    body = {"days": [d.isoformat() for d in days]} if days is not None else None
    made = await api.post(f"/weeks/{plan_id}/make", body)
    return {**made, "list": await _list_out(await api.get(f"/lists/{made['list_id']}"))}


@mcp.tool(annotations=REMOVE)
async def skip_week(plan_id: Id) -> dict[str, Any]:
    """Not this week: hide Chef's plan without making a list, for good. It doesn't count against the meals."""
    return await api.post(f"/weeks/{plan_id}/skip")


# --- Discover ---


@mcp.tool(annotations=READ)
async def list_suggestions(
    status: Annotated[
        Literal["new", "saving", "saved", "failed"] | None, Field(description="Only cards in this state")
    ] = None,
    limit: Annotated[int, Field(ge=1, le=60)] = 20,
) -> dict[str, Any]:
    """Chef's ideas in Discover, newest first, each with why it suits them and whether it is new, saving, saved or failed."""
    cards = await api.get("/suggestions/")
    if status:
        cards = [c for c in cards if c["status"] == status]
    return {"total": len(cards), "suggestions": cards[:limit]}


@mcp.tool(annotations=MAKE)
async def refresh_suggestions(
    diet: Annotated[str | None, Field(description='e.g. "vegetarian"')] = None,
    ease: Annotated[str | None, Field(description='e.g. "under 30 minutes"')] = None,
    notes: Annotated[str | None, Field(description="Anything else to go by this time")] = None,
) -> dict[str, Any]:
    """Ask Chef for new ideas from their taste, as Refresh in Discover does. Takes up to a minute; if your call times out, list_suggestions shows them once they are in."""
    return {"suggestions": await api.post("/suggestions/refresh", {"diet": diet, "ease": ease, "notes": notes})}


@mcp.tool(annotations=ADD)
async def add_suggestions(
    suggestions: Annotated[list[SuggestionCreate], Field(min_length=1, max_length=20)],
) -> dict[str, Any]:
    """Put your own ideas in Discover as cards, such as recipes you found on the web. Give each a reason it suits them and, when you have one, the recipe's link (source_url), which saving imports."""
    return {"added": await api.post("/suggestions/", {"suggestions": [s.model_dump() for s in suggestions]})}


@mcp.tool(annotations=MAKE)
async def save_suggestion(
    suggestion_id: Id,
    list_id: Annotated[str | None, Field(description="Also put the recipe on this list once it is made")] = None,
    wait_seconds: WaitSeconds = DEFAULT_WAIT,
) -> dict[str, Any]:
    """Save one of Chef's ideas as a recipe, as Save on a card does. It is made in the background."""
    card = await api.post(f"/suggestions/{suggestion_id}/save", {"list_id": list_id})
    until = _deadline(wait_seconds)
    while card["status"] == "saving" and time.monotonic() < until:
        await asyncio.sleep(POLL_EVERY)
        card = next((s for s in await api.get("/suggestions/") if s["id"] == suggestion_id), card)
    if card["status"] == "saved" and card.get("recipe_id"):
        return {"status": "saved", "recipe": _recipe_out(await api.get(f"/recipes/{card['recipe_id']}"))}
    if card["status"] == "failed":
        raise ToolError(card.get("error") or "The idea couldn't be saved. Try again.")
    return {"status": card["status"], "next": "Still saving. list_suggestions shows when it is done."}


@mcp.tool(annotations=CHANGE)
async def set_suggestion(
    suggestion_id: Id,
    status: Annotated[
        Literal["dismissed", "cleared", "new"],
        Field(
            description="dismissed is Not for me, which Chef learns from; cleared just hides it; new brings it back"
        ),
    ],
) -> dict[str, Any]:
    """Say Not for me to an idea, hide it, or bring it back."""
    return await api.patch(f"/suggestions/{suggestion_id}", {"status": status})


@mcp.tool(annotations=CHANGE)
async def clear_suggestions(
    suggestion_ids: Annotated[list[str] | None, Field(description="Left out, every card in Discover")] = None,
    only_new: Annotated[bool, Field(description="Leave cards that were saved or failed")] = False,
) -> dict[str, Any]:
    """Clear Discover's cards without it counting against them, as Clear does."""
    return await api.post("/suggestions/clear", {"ids": suggestion_ids, "only_new": only_new})


# --- Cook and what Chef remembers ---


@mcp.tool(annotations=ADD)
async def log_meal(
    recipe_id: Id,
    rating: Annotated[int | None, Field(ge=1, le=5, description="How it went")] = None,
    meal_key: Annotated[
        str | None, Field(description="The meal_key a log_meal answered with, to rate that dinner afterwards")
    ] = None,
    list_id: Annotated[
        str | None, Field(description="The list it was cooked from, whose meal is then ticked cooked")
    ] = None,
) -> dict[str, Any]:
    """Record that they cooked a recipe, as finishing Cook does: the dinner for Chef, the rating on the recipe, and the meal ticked cooked on its list. Chef learns their taste from these."""
    try:
        key = str(UUID(meal_key)) if meal_key else str(uuid4())
    except ValueError as exc:
        raise ToolError("That isn't a meal_key from log_meal") from exc
    meal = await api.put(f"/meals/{key}", {"recipe_id": recipe_id, "rating": rating})
    if rating is not None:
        # Cook's stars rate the recipe too, which is what Chef's suggestions go by.
        await api.patch(f"/recipes/{recipe_id}/rating", {"rating": rating})
    if list_id:
        await api.put(f"/lists/{list_id}/recipes/{recipe_id}/cooked", {"cooked": True})
    return {"meal_key": key, **meal}


@mcp.tool(annotations=READ)
async def list_preferences() -> dict[str, Any]:
    """What Chef goes by, as Settings > What Chef knows shows: what they said (source told) and what Chef noticed (inferred). `never` is a hard rule."""
    return {"preferences": await api.get("/preferences")}


@mcp.tool(annotations=CHANGE)
async def remember_preference(
    subject: Annotated[str, Field(min_length=1, max_length=80, description='e.g. "mushrooms" or "fish"')],
    stance: Annotated[
        Literal["never", "avoid", "less", "more", "prefer"],
        Field(description="never is a hard rule; avoid and less steer away; prefer and more steer towards"),
    ],
) -> dict[str, Any]:
    """Keep a lasting taste they told you, like "no mushrooms" (never) or "more fish" (more). Saying it again about a subject replaces it."""
    return await api.post("/preferences", {"subject": subject, "stance": stance})


@mcp.tool(annotations=CHANGE)
async def forget_preference(
    preference_id: Id,
    forgotten: Annotated[bool, Field(description="false brings it back")] = True,
) -> dict[str, Any]:
    """Forget something Chef knows about them, or bring it back."""
    return await api.patch(f"/preferences/{preference_id}", {"forgotten": forgotten})


# --- Settings ---


@mcp.tool(annotations=READ)
async def get_settings() -> dict[str, Any]:
    """Their settings: aisles in shop order, the day their week starts, variety, and when Chef plans the week on its own (UK time)."""
    aisles, plan, weekly = await asyncio.gather(
        api.get("/settings/categories"), api.get("/settings/plan"), api.get("/settings/weekly-plan")
    )
    return {
        "aisles": [a["name"] for a in sorted(aisles, key=lambda a: a["order"])],
        **plan,
        **weekly,
    }


@mcp.tool(annotations=CHANGE)
async def set_aisles(
    aisles: Annotated[list[str], Field(min_length=1, description="Every aisle, in the order they walk the shop")],
) -> dict[str, Any]:
    """Replace their aisles with these, in this order."""
    saved = await api.put(
        "/settings/categories", {"categories": [{"name": a, "order": n} for n, a in enumerate(aisles)]}
    )
    return {"aisles": [a["name"] for a in saved]}


@mcp.tool(annotations=CHANGE)
async def set_plan_settings(
    week_start_weekday: Annotated[int | None, Field(ge=0, le=6, description="0 is Monday, 6 is Sunday")] = None,
    variety_days: Annotated[
        int | None, Field(ge=1, le=7, description="Days before a meal counts as recent again")
    ] = None,
) -> dict[str, Any]:
    """Choose the day their week starts and how much variety Chef aims for. Anything left out stays."""
    return await api.put(
        "/settings/plan", {"week_start_weekday": week_start_weekday, "variety_days": variety_days}
    )


@mcp.tool(annotations=CHANGE)
async def set_weekly_plan(
    enabled: Annotated[bool | None, Field(description="false stops Chef planning on its own, true starts it")] = None,
    weekday: Weekday | None = None,
    hour: Annotated[int | None, Field(ge=0, le=23, description="UK time")] = None,
) -> dict[str, Any]:
    """Choose when Chef plans their coming week on its own. Anything left out stays."""
    current = await api.get("/settings/weekly-plan")
    return await api.put(
        "/settings/weekly-plan",
        {
            "weekly_plan": current["weekly_plan"] if enabled is None else enabled,
            "weekly_plan_weekday": current["weekly_plan_weekday"] if weekday is None else weekday,
            "weekly_plan_hour": current["weekly_plan_hour"] if hour is None else hour,
        },
    )


# --- Calendar ---


@mcp.tool(annotations=READ)
async def get_calendar() -> dict[str, Any]:
    """Their Google Calendar connection: whether it is connected, which calendars count, and when dinner is."""
    return await api.get("/calendar")


@mcp.tool(annotations=READ)
async def get_busy_times(
    start: Annotated[datetime, Field(description="With a time zone, e.g. 2026-12-28T00:00:00Z")],
    end: Annotated[datetime, Field(description="With a time zone; at most a month after start")],
) -> dict[str, Any]:
    """When they are busy, from their chosen calendars, to plan quick dinners on busy evenings."""
    return await api.get("/calendar/busy", start=start.isoformat(), end=end.isoformat())


@mcp.tool(annotations=CHANGE)
async def get_calendar_connect_link(
    return_to: Annotated[
        str,
        Field(
            description="The Omlete web app page to come back to after signing in: its Railway address "
            "(https://<name>.up.railway.app/settings), or http://127.0.0.1:5173/settings locally"
        ),
    ],
) -> dict[str, Any]:
    """A Google sign-in link for the person to open and connect their calendar. Only they can agree to it."""
    return await api.get("/calendar/google/start", return_to=return_to)


@mcp.tool(annotations=CHANGE)
async def set_calendar_settings(
    calendar_ids: Annotated[list[str] | None, Field(description="The calendars that count")] = None,
    dinner_start: Annotated[str | None, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="HH:MM")] = None,
    dinner_end: Annotated[str | None, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="HH:MM")] = None,
) -> dict[str, Any]:
    """Choose which calendars count and when dinner is. Anything left out stays."""
    return await api.put(
        "/calendar/settings",
        {"calendar_ids": calendar_ids, "dinner_start": dinner_start, "dinner_end": dinner_end},
    )


@mcp.tool(annotations=REMOVE)
async def disconnect_calendar() -> dict[str, Any]:
    """Disconnect their Google Calendar. Connecting again needs them to sign in."""
    return await api.delete("/calendar")


# --- Chef ---


def _chef_reply(stream: str) -> dict[str, Any]:
    """Chef's reply from its stream: what it said, and what it changed with each change's undo id."""
    text, changes, errors = [], [], []
    for line in stream.splitlines():
        if not line.startswith("data: {"):
            continue
        event = json.loads(line[6:])
        if event.get("type") == "text-delta":
            text.append(event.get("delta", ""))
        elif event.get("type") == "tool-output-available":
            out = event.get("output")
            if isinstance(out, dict) and out.get("done"):
                changes.append({"done": out["done"], "undo": out.get("undo")})
        elif event.get("type") == "error":
            errors.append(event.get("errorText", "Chef ran into a problem"))
    if errors and not text:
        raise ToolError(errors[0])
    return {"reply": "".join(text).strip(), "changes": changes}


def _resendable(messages: list[dict]) -> list[dict]:
    """A kept chat as the web sends it back (client/src/lib/chef.ts): photos are kept without
    their bytes, so they are left out, as are tool calls that never finished."""
    out = []
    for m in messages:
        parts = [
            p
            for p in m.get("parts", [])
            if not (p.get("type") == "file" and not p.get("url"))
            and not (str(p.get("type", "")).startswith("tool-") and p.get("state") != "output-available")
        ]
        if parts:
            out.append({**m, "parts": parts})
    return out


@mcp.tool(annotations=MAKE)
async def ask_chef(
    message: Annotated[str, Field(min_length=1)],
    chat_id: Annotated[
        str | None, Field(description="Carry on a conversation: the chat_id an ask_chef answered with")
    ] = None,
    photos: Annotated[list[Photo] | None, Field(max_length=6)] = None,
    screen: Annotated[
        str | None,
        Field(description='Where "this" points, as an app path: /list/<id> or /recipe/<id>'),
    ] = None,
) -> dict[str, Any]:
    """Talk to Chef, Omlete's own cooking agent, as the Chef sidebar does. It acts on what you say and answers what it changed. The conversation shows in their Past chats. A reply can take a minute; if your call times out, get_chef_chat shows it before you ask again."""
    previous: list = []
    if chat_id:
        previous = _resendable((await api.get(f"/chef/chats/{chat_id}"))["messages"])
    else:
        chat_id = str(uuid4())
    parts: list[dict] = [{"type": "text", "text": message}]
    for photo in photos or []:
        kind = photo.media_type or "image/jpeg"
        parts.append({"type": "file", "mediaType": kind, "url": f"data:{kind};base64,{photo.data.split(',', 1)[-1]}"})
    body: dict[str, Any] = {
        "trigger": "submit-message",
        "id": chat_id,
        "messages": [*previous, {"id": str(uuid4()), "role": "user", "parts": parts}],
    }
    if screen:
        body["page"] = {"path": screen}
    response = await api.raw("POST", "/chef/chat", json=body)
    if response.status_code >= 400:
        raise ToolError(f"Chef couldn't answer: {api._detail(response)} ({response.status_code})")
    return {"chat_id": chat_id, **_chef_reply(response.text)}


@mcp.tool(annotations=READ)
async def list_chef_chats() -> dict[str, Any]:
    """Past conversations with Chef, newest first."""
    return {"chats": await api.get("/chef/chats")}


@mcp.tool(annotations=READ)
async def get_chef_chat(chat_id: Id) -> dict[str, Any]:
    """One past conversation with Chef: who said what, and each change Chef made with its undo id and whether it can still be undone."""
    chat = await api.get(f"/chef/chats/{chat_id}")
    undoable, undone = set(chat.get("undoable", [])), set(chat.get("undone", []))
    messages = []
    for m in chat["messages"]:
        text = "".join(p.get("text", "") for p in m.get("parts", []) if p.get("type") == "text").strip()
        changes = [
            {
                "done": p["output"]["done"],
                "undo": p["output"].get("undo"),
                "can_undo": p["output"].get("undo") in undoable,
                "undone": p["output"].get("undo") in undone,
            }
            for p in m.get("parts", [])
            if str(p.get("type", "")).startswith("tool-") and isinstance(p.get("output"), dict) and p["output"].get("done")
        ]
        photos = sum(1 for p in m.get("parts", []) if p.get("type") == "file")
        messages.append({"role": m["role"], "text": text, **({"changes": changes} if changes else {}), **({"photos": photos} if photos else {})})
    return {"id": chat["id"], "title": chat["title"], "messages": messages}


@mcp.tool(annotations=CHANGE)
async def undo_change(undo: Annotated[str, Field(description="An undo id from a change Chef made")]) -> dict[str, Any]:
    """Put back what one of Chef's changes changed, as its Undo does. Refused when something else has changed it since."""
    return await api.post(f"/chef/actions/{undo}/undo")

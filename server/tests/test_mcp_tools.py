"""The MCP tools, driven through a real MCP client session as another agent would drive them.

Each test is something a person does in the apps, done over MCP instead, and
checked in what the apps read back. Models never run: the database is in
memory and the model calls are stubbed.
"""

import base64
import json
from contextlib import asynccontextmanager
from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from beanie import init_beanie
from fastapi import HTTPException
from mcp.shared.memory import create_connected_server_and_client_session
from mongomock_motor import AsyncMongoMockClient

import data_models as d
import main
import mcp_server
from chef import chat
from lib.types import IngredientRecipe
from tests.test_chef_chat import calling

ALL_DOCUMENTS = [
    d.IngredientDocument,
    d.RecipeDocument,
    d.ListDocument,
    d.UserSettingsDocument,
    d.SuggestionDocument,
    d.RecipeJobDocument,
    d.ChefActionDocument,
    d.ChefChatDocument,
    d.MealLogDocument,
    d.PreferenceDocument,
    d.WeekPlanDocument,
    d.CalendarConnectionDocument,
    d.RecipeImageDocument,
    d.DeviceDocument,
]


@pytest.fixture
async def db():
    client = AsyncMongoMockClient()
    await init_beanie(database=client["mcp_test"], document_models=ALL_DOCUMENTS)
    mcp_server.api.use_app(main.app)
    yield
    client.close()


@pytest.fixture
async def agent(db):
    return Agent()


class Agent:
    """An MCP client, with each tool answer read back as JSON.

    Each call connects a session of its own: a session held open across a
    test would be closed by the fixture in another task, which anyio refuses.
    """

    async def raw(self, tool: str, **args):
        async with create_connected_server_and_client_session(mcp_server.mcp) as session:
            return await session.call_tool(tool, args)

    async def list_tools(self):
        async with create_connected_server_and_client_session(mcp_server.mcp) as session:
            return (await session.list_tools()).tools

    async def __call__(self, tool: str, **args):
        result = await self.raw(tool, **args)
        text = "".join(c.text for c in result.content if c.type == "text")
        assert not result.isError, f"{tool} failed: {text}"
        if result.structuredContent is not None:
            return result.structuredContent
        return json.loads(text)

    async def refused(self, tool: str, **args) -> str:
        result = await self.raw(tool, **args)
        assert result.isError, f"{tool} should have been refused"
        return "".join(c.text for c in result.content if c.type == "text")


async def a_recipe(title="Dal", *ingredients, minutes=None, rating=None) -> str:
    r = d.RecipeDocument(
        title=title,
        instructions=["Cook it."],
        ingredients=[
            IngredientRecipe(name=n, unit="g", amount=100, category="Pantry & Dry Goods")
            for n in (ingredients or ("lentils",))
        ],
        total_minutes=minutes,
        rating=rating,
    )
    await r.insert()
    return str(r.id)


async def an_ingredient(name: str, aisle: str) -> None:
    await d.IngredientDocument(name=name, unit="g", category=aisle, embedding=[0.0]).insert()


# --- The tools an agent sees ---


async def test_an_agent_sees_every_tool_with_instructions(agent):
    tools = await agent.list_tools()
    assert len(tools) >= 50
    by_name = {t.name: t for t in tools}
    assert by_name["get_recipe"].annotations.readOnlyHint is True
    assert by_name["delete_list"].annotations.destructiveHint is True
    assert by_name["create_recipe_from_description"].annotations.openWorldHint is True
    assert "Omlete" in mcp_server.mcp.instructions


# --- Plan: a week list from start to shop ---


async def test_plan_a_week_and_shop_it(agent):
    dal = await a_recipe("Dal", "lentils", "spinach")
    await an_ingredient("milk", "Dairy & Eggs")
    monday = date(2026, 12, 28)

    week = await agent("create_list", name="Christmas week", week_start=monday.isoformat())
    assert week["name"] == "Christmas week"
    assert [day["date"] for day in week["days"]][0] == monday.isoformat()
    assert len(week["days"]) == 7

    week = await agent("plan_day", list_id=week["id"], day=monday.isoformat(), recipe_id=dal)
    assert week["days"][0]["recipe"] == "Dal"
    assert week["meals"] == [{"recipe_id": dal, "title": "Dal", "cooked": False}]
    names = {i["name"] for a in week["aisles"] for i in a["items"]}
    assert {"lentils", "spinach"} <= names
    assert all(i["from_meals"] == ["Dal"] for a in week["aisles"] for i in a["items"])

    tuesday = (monday + timedelta(days=1)).isoformat()
    week = await agent("plan_day", list_id=week["id"], day=tuesday, meal_text="Leftovers")
    assert week["days"][1]["meal_text"] == "Leftovers"
    wednesday = (monday + timedelta(days=2)).isoformat()
    week = await agent("plan_day", list_id=week["id"], day=wednesday, eating_out=True)
    assert week["days"][2]["eating_out"] is True

    refused = await agent.refused(
        "plan_day", list_id=week["id"], day=tuesday, recipe_id=dal, meal_text="Soup"
    )
    assert "not recipe_id and meal_text" in refused
    assert "Say what to plan" in await agent.refused("plan_day", list_id=week["id"], day=tuesday)

    # Quick and Out mark the night and keep its dinner, as the app's toggles do.
    week = await agent("plan_day", list_id=week["id"], day=monday.isoformat(), quick=True)
    assert week["days"][0]["quick"] is True and week["days"][0]["recipe"] == "Dal"
    # A meal wins over Out, as in the app: Out on a planned night keeps the meal.
    week = await agent("plan_day", list_id=week["id"], day=tuesday, eating_out=True)
    assert week["days"][1]["eating_out"] is False and week["days"][1]["meal_text"] == "Leftovers"
    week = await agent("plan_day", list_id=week["id"], day=wednesday, eating_out=False)
    assert week["days"][2]["eating_out"] is False
    assert "not both" in await agent.refused(
        "plan_day", list_id=week["id"], day=tuesday, recipe_id=dal, eating_out=True
    )
    # Clearing a day keeps its recipe on the list as an any-day meal.
    thursday = (monday + timedelta(days=3)).isoformat()
    await agent("plan_day", list_id=week["id"], day=thursday, recipe_id=dal)
    week = await agent("plan_day", list_id=week["id"], day=thursday, clear=True)
    assert week["days"][3]["recipe"] is None and week["meals"][0]["title"] == "Dal"

    added = await agent(
        "add_items", list_id=week["id"],
        items=[{"name": "milk", "amount": 2, "unit": "l"}, {"name": "candles", "aisle": "Household"}],
    )
    assert [(i["name"], i["aisle"]) for i in added["added"]] == [("milk", "Dairy & Eggs"), ("candles", "Household")]

    milk = added["added"][0]["id"]
    item = await agent("update_item", list_id=week["id"], item_id=milk, name="oat milk", clear=["amount"])
    assert item["name"] == "oat milk" and item["amount"] is None and item["unit"] == "l"
    assert "Say what to change" in await agent.refused("update_item", list_id=week["id"], item_id=milk)

    refused = await agent.refused("tick_items", list_id=week["id"], item_ids=[milk, "nope"])
    assert "nothing was ticked" in refused
    shopped = await agent("tick_items", list_id=week["id"], item_ids=[milk, added["added"][1]["id"]])
    assert shopped["ticked"] == 2
    assert "oat milk" not in shopped["still_to_get"] and "lentils" in shopped["still_to_get"]

    # What the apps read back is what the agent did.
    seen = (await _app_get(f"/api/lists/{week['id']}"))
    assert {i["name"]: i["checked"] for i in seen["items"]}["oat milk"] is True

    await agent("set_meal_cooked", list_id=week["id"], recipe_id=dal)
    lists = (await agent("list_lists"))["lists"]
    assert lists[0]["recipes"] == [{"id": dal, "title": "Dal", "cooked": True}]

    gone = await agent("remove_item", list_id=week["id"], item_id=added["added"][1]["id"])
    assert gone["removed"]["name"] == "candles"

    week = await agent("remove_meal_from_list", list_id=week["id"], recipe_id=dal)
    assert week["meals"] == []
    assert {i["name"] for a in week["aisles"] for i in a["items"]} == {"oat milk"}


async def test_lists_are_made_renamed_copied_and_deleted(agent):
    plain = await agent("create_list")
    assert plain["week_start"] is None and plain["days"] == []
    renamed = await agent("rename_list", list_id=plain["id"], name="Party")
    assert renamed["name"] == "Party"
    dal = await a_recipe()
    await agent("add_meal_to_list", list_id=plain["id"], recipe_id=dal)
    copy = await agent("duplicate_list", list_id=plain["id"])
    assert copy["id"] != plain["id"] and copy["meals"][0]["title"] == "Dal"
    assert (await agent("delete_list", list_id=plain["id"]))["done"] == "Deleted Party"
    assert [l["id"] for l in (await agent("list_lists"))["lists"]] == [copy["id"]]
    assert "not found" in (await agent.refused("get_list", list_id=plain["id"])).lower()


async def test_an_item_sent_again_with_its_id_is_added_once(agent):
    lst = await agent("create_list")
    item = {"id": "agent-1", "name": "eggs", "aisle": "Dairy & Eggs"}
    await agent("add_items", list_id=lst["id"], items=[item])
    await agent("add_items", list_id=lst["id"], items=[item])
    assert (await agent("get_list", list_id=lst["id"]))["item_count"] == 1


async def test_items_go_on_no_list_that_isnt_there(agent):
    refused = await agent.refused("add_items", list_id="6b2bd9db860b89e40e2fec05", items=[{"name": "milk"}])
    assert "not found" in refused.lower()


async def test_items_in_an_aisle_are_put_in_order(agent):
    lst = await agent("create_list")
    added = await agent(
        "add_items", list_id=lst["id"],
        items=[{"name": n, "aisle": "Produce"} for n in ("apples", "pears", "plums")],
    )
    ids = [i["id"] for i in added["added"]]
    reordered = await agent("reorder_items", list_id=lst["id"], aisle="Produce", item_ids=ids[::-1])
    assert [i["name"] for i in reordered["aisles"][0]["items"]] == ["plums", "pears", "apples"]


async def test_a_list_shows_items_by_aisle_in_shop_order(agent):
    await agent("set_aisles", aisles=["Bakery", "Produce"])
    lst = await agent("create_list")
    await agent(
        "add_items", list_id=lst["id"],
        items=[{"name": "kale", "aisle": "Produce"}, {"name": "bread", "aisle": "Bakery"}],
    )
    shown = await agent("get_list", list_id=lst["id"])
    assert [a["aisle"] for a in shown["aisles"]] == ["Bakery", "Produce"]


# --- Explore: recipes ---


async def test_find_read_rate_edit_and_delete_recipes(agent):
    quick = await a_recipe("Pesto pasta", "pasta", "basil", minutes=15, rating=5)
    await a_recipe("Slow ragu", "beef", minutes=180, rating=3)

    found = await agent("list_recipes", query="BASIL")
    assert [r["title"] for r in found["recipes"]] == ["Pesto pasta"]
    assert (await agent("list_recipes", max_minutes=30))["total"] == 1
    assert (await agent("list_recipes", min_rating=4))["recipes"][0]["id"] == quick

    recipe = await agent("get_recipe", recipe_id=quick)
    assert recipe["id"] == quick
    assert [(i["index"], i["name"]) for i in recipe["ingredients"]] == [(0, "pasta"), (1, "basil")]

    assert (await agent("rate_recipe", recipe_id=quick, stars=4))["rating"] == 4
    refused = await agent.refused("rate_recipe", recipe_id=quick, stars=9)
    assert "stars" in refused.lower() or "less than or equal" in refused

    edited = await agent("update_recipe", recipe_id=quick, title="Pesto linguine")
    assert edited["title"] == "Pesto linguine" and len(edited["ingredients"]) == 2

    await agent("set_ingredient_on_lists", recipe_id=quick, ingredient_index=1, on_lists=False)
    lst = await agent("create_list")
    lst = await agent("add_meal_to_list", list_id=lst["id"], recipe_id=quick)
    assert {i["name"] for a in lst["aisles"] for i in a["items"]} == {"pasta"}

    # Mongomock has no array filters, which clearing the recipe's days uses.
    with patch("services.recipes.ListDocument.get_motor_collection") as lists_collection:
        lists_collection.return_value.update_many = AsyncMock()
        deleted = await agent("delete_recipe", recipe_id=quick)
    assert deleted["done"] == "Deleted Pesto linguine"
    assert (await agent("list_recipes"))["total"] == 1


async def test_a_recipe_from_a_description_is_made_and_waited_for(agent):
    async def generate(prompt):
        r = d.RecipeDocument(title="Weeknight dal", instructions=["Simmer."], ingredients=[])
        await r.insert()
        return r

    with patch("services.recipes.generate", side_effect=generate):
        made = await agent("create_recipe_from_description", description="a quick dal")
    assert made["status"] == "saved"
    assert made["recipe"]["title"] == "Weeknight dal"
    assert (await agent("list_recipes"))["recipes"][0]["title"] == "Weeknight dal"


async def test_a_slow_recipe_answers_a_job_to_check_later(agent):
    import asyncio

    release = asyncio.Event()

    async def generate(prompt):
        await release.wait()
        r = d.RecipeDocument(title="Slow stew", instructions=["Wait."], ingredients=[])
        await r.insert()
        return r

    with patch("services.recipes.generate", side_effect=generate):
        started = await agent("create_recipe_from_description", description="stew", wait_seconds=0)
        assert started["status"] == "working"
        release.set()
        done = await agent("check_recipe_job", job_key=started["job_key"], wait_seconds=10)
    assert done["recipe"]["title"] == "Slow stew"
    assert "job_key" in await agent.refused("check_recipe_job", job_key="nope")


async def test_a_link_with_no_recipe_is_refused_in_plain_words(agent):
    with patch("services.recipes.import_url", AsyncMock(side_effect=HTTPException(404, "No recipe"))):
        refused = await agent.refused("import_recipe_from_link", url="https://example.com/blog")
    assert refused.endswith("There's no recipe on that page.")


async def test_a_link_already_saved_answers_its_recipe(agent):
    from services.errors import AlreadyImported

    dal = await a_recipe("Dal")
    with patch("services.recipes.import_url", AsyncMock(side_effect=AlreadyImported(dal))):
        made = await agent("import_recipe_from_link", url="https://example.com/dal")
    assert made["status"] == "already_imported" and made["recipe"]["id"] == dal


async def test_photos_become_one_recipe(agent):
    sent = []

    async def from_images(images):
        sent.extend(images)
        r = d.RecipeDocument(title="From the book", instructions=["Bake."], ingredients=[])
        await r.insert()
        return r

    png = base64.b64encode(_tiny_png()).decode()
    with patch("services.recipes.from_images", side_effect=from_images):
        made = await agent(
            "create_recipe_from_photos",
            photos=[{"data": png, "media_type": "image/png"}, {"data": f"data:image/png;base64,{png}"}],
        )
    assert made["recipe"]["title"] == "From the book"
    assert len(sent) == 2
    assert "base64" in await agent.refused("create_recipe_from_photos", photos=[{"data": "%%%"}])


async def test_a_recipe_photo_is_shown_or_explained(agent):
    dal = await a_recipe("Dal")
    result = await agent.raw("get_recipe_photo", recipe_id=dal)
    assert "no photo" in result.content[0].text
    image = d.RecipeImageDocument(recipe_id=dal, model="test", prompt="Dal", content_type="image/png", data=_tiny_png())
    await image.insert()
    recipe = await d.RecipeDocument.get(dal)
    recipe.image_url = f"/api/recipe-images/{image.id}"
    await recipe.save()
    result = await agent.raw("get_recipe_photo", recipe_id=dal)
    assert result.content[0].type == "image" and result.content[0].mimeType == "image/png"


# --- Chef's week, Discover, Cook and memory ---


async def test_make_chefs_week_into_a_list_and_undo_it(agent):
    dal = await a_recipe("Dal", "lentils")
    stew = await a_recipe("Stew", "beans")
    monday = date.today() - timedelta(days=date.today().weekday())
    plan = d.WeekPlanDocument(
        week_of=monday,
        note="A cosy week",
        meals=[
            d.PlannedMeal(day=monday, title="Dal", reason="You loved it", recipe_id=dal),
            d.PlannedMeal(day=monday + timedelta(days=1), title="Stew", reason="Quick", recipe_id=stew),
        ],
    )
    await plan.insert()

    shown = await agent("get_week_plan")
    assert shown["plan"]["id"] == str(plan.id) and shown["missed_week_of"] is None
    home = await agent("get_home")
    assert home["chefs_week"]["note"] == "A cosy week"

    made = await agent("make_week_list", plan_id=str(plan.id), days=[monday.isoformat()])
    assert made["list"]["meals"] == [{"recipe_id": dal, "title": "Dal", "cooked": False}]
    assert (await agent("get_week_plan"))["plan"] is None

    undone = await agent("undo_change", undo=made["undo"])
    assert undone["undone"] is True
    assert ((await agent("list_lists"))["lists"]) == []


async def test_skip_chefs_week(agent):
    plan = d.WeekPlanDocument(week_of=date.today(), note="", meals=[])
    await plan.insert()
    assert (await agent("skip_week", plan_id=str(plan.id)))["ok"] is True
    assert (await agent("get_week_plan"))["plan"] is None


async def test_discover_ideas_added_dismissed_and_cleared(agent):
    added = (await agent(
        "add_suggestions",
        suggestions=[
            {"title": "Miso aubergine", "reason": "You like Japanese food", "source_url": "https://example.com/miso"},
            {"title": "Fish pie", "reason": "More fish"},
        ],
    ))["added"]
    assert [s["origin"] for s in added] == ["agent", "agent"]
    ids = [s["id"] for s in added]
    assert {s["title"] for s in (await agent("list_suggestions"))["suggestions"]} == {"Miso aubergine", "Fish pie"}

    assert (await agent("set_suggestion", suggestion_id=ids[0], status="dismissed"))["status"] == "dismissed"
    assert [s["title"] for s in (await agent("list_suggestions"))["suggestions"]] == ["Fish pie"]
    assert (await agent("clear_suggestions"))["cleared"] == 1
    assert (await agent("list_suggestions"))["suggestions"] == []


async def test_save_an_idea_onto_a_list(agent):
    async def generate(prompt):
        r = d.RecipeDocument(title="Fish pie", instructions=["Bake."], ingredients=[
            IngredientRecipe(name="haddock", unit="g", amount=400, category="Fish"),
        ])
        await r.insert()
        return r

    idea = (await agent("add_suggestions", suggestions=[{"title": "Fish pie"}]))["added"][0]
    lst = await agent("create_list")
    with patch("services.recipes.generate", side_effect=generate):
        saved = await agent("save_suggestion", suggestion_id=idea["id"], list_id=lst["id"], wait_seconds=10)
    assert saved["status"] == "saved" and saved["recipe"]["title"] == "Fish pie"
    assert (await agent("get_list", list_id=lst["id"]))["meals"][0]["title"] == "Fish pie"


async def test_cook_and_what_chef_remembers(agent):
    dal = await a_recipe("Dal")
    lst = await agent("create_list")
    await agent("add_meal_to_list", list_id=lst["id"], recipe_id=dal)
    logged = await agent("log_meal", recipe_id=dal, list_id=lst["id"])
    assert (await agent("get_list", list_id=lst["id"]))["meals"][0]["cooked"] is True
    again = await agent("log_meal", recipe_id=dal, rating=5, meal_key=logged["meal_key"])
    assert again["id"] == logged["id"] and again["rating"] == 5
    assert await d.MealLogDocument.count() == 1
    # Cook's stars rate the recipe as well, as the app does.
    assert (await agent("get_recipe", recipe_id=dal))["rating"] == 5

    pref = await agent("remember_preference", subject="mushrooms", stance="never")
    assert [(p["subject"], p["stance"]) for p in (await agent("list_preferences"))["preferences"]] == [("mushrooms", "never")]
    assert (await agent("forget_preference", preference_id=pref["id"]))["forgotten"] is True
    assert (await agent("list_preferences"))["preferences"] == []


async def test_settings_change_only_what_is_given(agent):
    before = await agent("get_settings")
    assert before["aisles"]
    assert (await agent("set_aisles", aisles=["Bakery", " bakery ", "Produce"]))["aisles"] == ["Bakery", "Produce"]
    await agent("set_plan_settings", week_start_weekday=0)
    weekly = await agent("set_weekly_plan", hour=19)
    assert weekly["weekly_plan_hour"] == 19
    assert weekly["weekly_plan"] == before["weekly_plan"]
    assert (await agent("set_weekly_plan", enabled=False))["weekly_plan_hour"] == 19
    assert weekly["weekly_plan_weekday"] == before["weekly_plan_weekday"]
    after = await agent("get_settings")
    assert after["week_start_weekday"] == 0 and after["aisles"] == ["Bakery", "Produce"]
    assert after["variety_days"] == before["variety_days"]


async def test_calendar_without_google_is_explained(agent):
    shown = await agent("get_calendar")
    assert shown["connected"] is False
    refused = await agent.refused(
        "get_busy_times", start="2026-12-28T00:00:00Z", end="2026-12-29T00:00:00Z"
    )
    assert "calendar" in refused.lower()


async def test_ask_chef_and_carry_on_the_conversation(agent):
    dal = await a_recipe("Dal")
    model, seen = calling(("rate_recipe", {"recipe_id": dal, "stars": 5}), reply="Rated it five stars.")
    with chat.agent.override(model=model):
        first = await agent("ask_chef", message="Dal was great, rate it 5")
    assert first["reply"] == "Rated it five stars."
    assert first["changes"][0]["done"] == "Rated Dal 5 stars"
    assert (await d.RecipeDocument.get(dal)).rating == 5

    model, seen = calling(reply="You're welcome.")
    with chat.agent.override(model=model):
        second = await agent("ask_chef", message="Thanks", chat_id=first["chat_id"])
    assert second["chat_id"] == first["chat_id"]
    chats = (await agent("list_chef_chats"))["chats"]
    assert [c["id"] for c in chats] == [first["chat_id"]]
    history = await agent("get_chef_chat", chat_id=first["chat_id"])
    assert [(m["role"], m["text"]) for m in history["messages"]] == [
        ("user", "Dal was great, rate it 5"),
        ("assistant", "Rated it five stars."),
        ("user", "Thanks"),
        ("assistant", "You're welcome."),
    ]
    assert history["messages"][1]["changes"][0]["can_undo"] is True

    await agent("undo_change", undo=first["changes"][0]["undo"])
    assert (await d.RecipeDocument.get(dal)).rating is None


# --- The HTTP endpoint ---


@asynccontextmanager
async def served():
    """The API as Railway serves it, with the MCP session manager running as the lifespan runs it.

    A context in the test, not a fixture: the session manager has to stop in
    the task it started in.
    """
    async with mcp_server.new_session_manager().run():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="https://omlete-api.up.railway.app") as client:
            yield client


INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
}
MCP_HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


async def test_the_endpoint_is_off_without_a_token(db, monkeypatch):
    monkeypatch.delenv("MCP_TOKEN", raising=False)
    async with served() as http:
        r = await http.post("/mcp", json=INITIALIZE, headers=MCP_HEADERS)
    assert r.status_code == 503 and "MCP_TOKEN" in r.json()["detail"]


async def test_the_endpoint_needs_the_token(db, monkeypatch):
    monkeypatch.setenv("MCP_TOKEN", "s3cret")
    async with served() as http:
        r = await http.post("/mcp", json=INITIALIZE, headers=MCP_HEADERS)
        assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
        r = await http.post("/mcp", json=INITIALIZE, headers={**MCP_HEADERS, "authorization": "Bearer nope"})
        assert r.status_code == 401
        r = await http.post("/mcp?token=nope", json=INITIALIZE, headers=MCP_HEADERS)
        assert r.status_code == 401


async def test_the_endpoint_answers_with_the_token(db, monkeypatch):
    monkeypatch.setenv("MCP_TOKEN", "s3cret")
    async with served() as http:
        for path, headers in (
            ("/mcp", {**MCP_HEADERS, "authorization": "Bearer s3cret"}),
            ("/mcp/?token=s3cret", MCP_HEADERS),
        ):
            r = await http.post(path, json=INITIALIZE, headers=headers)
            assert r.status_code == 200, r.text
            assert r.json()["result"]["serverInfo"]["name"] == "Omlete"
        call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "list_lists", "arguments": {}}}
        r = await http.post("/mcp", json=call, headers={**MCP_HEADERS, "authorization": "Bearer s3cret"})
        assert r.status_code == 200 and r.json()["result"]["isError"] is False


# --- Helpers ---


async def _app_get(path: str) -> dict:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t") as c:
        r = await c.get(path)
        assert r.status_code == 200
        return r.json()


def _tiny_png() -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (2, 2), "red").save(buf, format="PNG")
    return buf.getvalue()


async def test_the_calendar_link_names_the_api_the_agent_reached(db, monkeypatch):
    """Google sends the person back to the callback on the API's real domain, not an in-memory one."""
    monkeypatch.setenv("MCP_TOKEN", "s3cret")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.delenv("GOOGLE_REDIRECT_URI", raising=False)
    call = {
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "get_calendar_connect_link", "arguments": {"return_to": "https://omlete.up.railway.app/settings"}},
    }
    async with served() as http:
        r = await http.post("/mcp", json=call, headers={**MCP_HEADERS, "authorization": "Bearer s3cret"})
    url = r.json()["result"]["structuredContent"]["url"]
    from urllib.parse import parse_qs, urlparse

    assert parse_qs(urlparse(url).query)["redirect_uri"] == [
        "https://omlete-api.up.railway.app/api/calendar/google/callback"
    ]


def test_building_the_mcp_server_leaves_the_apps_logging_alone():
    import logging

    root = logging.getLogger()
    assert not any(type(h).__name__ == "RichHandler" for h in root.handlers)


async def test_carry_on_a_chat_that_had_photos(agent):
    """A kept chat's photos have no bytes, so they aren't sent back to the model."""
    png = base64.b64encode(_tiny_png()).decode()
    model, _ = calling(reply="Nice photo.")
    with chat.agent.override(model=model):
        first = await agent("ask_chef", message="Look", photos=[{"data": png, "media_type": "image/png"}])
    sent: list = []
    model, seen = calling(reply="Still here.")
    with chat.agent.override(model=model):
        second = await agent("ask_chef", message="And now?", chat_id=first["chat_id"])
    assert second["reply"] == "Still here."
    assert [m["text"] for m in (await agent("get_chef_chat", chat_id=first["chat_id"]))["messages"]][-1] == "Still here."

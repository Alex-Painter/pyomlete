"""An agent over MCP can do anything a person can in the apps: every route has an MCP tool.

The web and iOS apps do everything through these routes, so a route with no
tool is something the apps can do and an agent can't. A new route fails this
test until it gets a tool in mcp_server/tools.py, or a reason here why an
agent has no use for it (docs/MCP.md).
"""

import asyncio

from fastapi.routing import APIRoute

import main
from mcp_server import mcp

# Each route the apps call, and the tool that does the same.
ROUTE_TOOLS = {
    # Explore: recipes
    ("GET", "/api/recipes/"): "list_recipes",
    ("GET", "/api/recipes/{recipe_id}"): "get_recipe",
    ("GET", "/api/recipe-images/{image_id}"): "get_recipe_photo",
    # The web waits on these three; the tools start the iOS app's job for the
    # same work and wait on that, so a client that gives up loses nothing.
    ("POST", "/api/recipes/generate/"): "create_recipe_from_description",
    ("POST", "/api/recipes/import-from-url/"): "import_recipe_from_link",
    ("POST", "/api/recipes/extract-from-images/"): "create_recipe_from_photos",
    ("PUT", "/api/recipe-jobs/{key}/describe"): "create_recipe_from_description",
    ("PUT", "/api/recipe-jobs/{key}/link"): "import_recipe_from_link",
    ("PUT", "/api/recipe-jobs/{key}/photos"): "create_recipe_from_photos",
    ("GET", "/api/recipe-jobs/{key}"): "check_recipe_job",
    ("PUT", "/api/recipes/{recipe_id}"): "update_recipe",
    ("PATCH", "/api/recipes/{recipe_id}/rating"): "rate_recipe",
    ("DELETE", "/api/recipes/{recipe_id}"): "delete_recipe",
    ("PATCH", "/api/recipes/{recipe_id}/ingredients/{ingredient_index}/exclude"): "set_ingredient_on_lists",
    ("POST", "/api/recipes/{recipe_id}/image"): "generate_recipe_photo",
    ("GET", "/api/units"): "list_units",
    # Plan: lists, their days, meals and items
    ("GET", "/api/lists/"): "list_lists",
    ("GET", "/api/lists/{list_id}"): "get_list",
    ("POST", "/api/lists/"): "create_list",
    ("PATCH", "/api/lists/{list_id}"): "rename_list",
    ("DELETE", "/api/lists/{list_id}"): "delete_list",
    ("POST", "/api/lists/{list_id}/duplicate"): "duplicate_list",
    ("POST", "/api/lists/{list_id}/recipes"): "add_meal_to_list",
    ("DELETE", "/api/lists/{list_id}/recipes/{recipe_id}"): "remove_meal_from_list",
    ("PUT", "/api/lists/{list_id}/recipes/{recipe_id}/cooked"): "set_meal_cooked",
    ("PUT", "/api/lists/{list_id}/days/{day}"): "plan_day",
    ("POST", "/api/lists/{list_id}/items"): "add_items",
    ("POST", "/api/categorize"): "suggest_aisle",
    ("PATCH", "/api/lists/{list_id}/items/{item_id}"): "update_item",
    ("DELETE", "/api/lists/{list_id}/items/{item_id}"): "remove_item",
    ("PUT", "/api/lists/{list_id}/items/reorder"): "reorder_items",
    # Chef's week
    ("GET", "/api/weeks/current"): "get_week_plan",
    ("GET", "/api/weeks/missed"): "get_week_plan",
    ("GET", "/api/weeks/ideas"): "get_week_plan",
    ("POST", "/api/weeks/plan"): "plan_week",
    ("POST", "/api/weeks/{plan_id}/make"): "make_week_list",
    ("POST", "/api/weeks/{plan_id}/skip"): "skip_week",
    # Discover
    ("GET", "/api/suggestions/"): "list_suggestions",
    ("POST", "/api/suggestions/refresh"): "refresh_suggestions",
    ("POST", "/api/suggestions/"): "add_suggestions",
    ("POST", "/api/suggestions/{suggestion_id}/save"): "save_suggestion",
    ("PATCH", "/api/suggestions/{suggestion_id}"): "set_suggestion",
    ("POST", "/api/suggestions/clear"): "clear_suggestions",
    # Cook, and what Chef remembers
    ("PUT", "/api/meals/{key}"): "log_meal",
    ("GET", "/api/preferences"): "list_preferences",
    ("POST", "/api/preferences"): "remember_preference",
    ("PATCH", "/api/preferences/{pref_id}"): "forget_preference",
    # Settings
    ("GET", "/api/settings/categories"): "get_settings",
    ("GET", "/api/settings/plan"): "get_settings",
    ("GET", "/api/settings/weekly-plan"): "get_settings",
    ("PUT", "/api/settings/categories"): "set_aisles",
    ("PUT", "/api/settings/plan"): "set_plan_settings",
    ("PUT", "/api/settings/weekly-plan"): "set_weekly_plan",
    ("GET", "/api/calendar"): "get_calendar",
    ("GET", "/api/calendar/busy"): "get_busy_times",
    ("GET", "/api/calendar/google/start"): "get_calendar_connect_link",
    ("PUT", "/api/calendar/settings"): "set_calendar_settings",
    ("DELETE", "/api/calendar"): "disconnect_calendar",
    # Chef
    ("POST", "/api/chef/chat"): "ask_chef",
    ("GET", "/api/chef/chats"): "list_chef_chats",
    ("GET", "/api/chef/chats/{chat_id}"): "get_chef_chat",
    ("POST", "/api/chef/actions/{action_id}/undo"): "undo_change",
}

# Routes with no tool, and why an agent has no use for them.
NO_TOOL = {
    # Google sends the person's browser here after they agree; an agent can't agree for them.
    ("GET", "/api/calendar/google/callback"): "the person's own consent on Google's screen",
    # A phone registers its own push token for notifications.
    ("PUT", "/api/devices/{token}"): "the phone's own registration",
    ("DELETE", "/api/devices/{token}"): "the phone's own registration",
}

# Tools that bring several screens' reads together, with no route of their own.
COMBINED = {"get_home": "Home", "tick_items": "Shop, ticking several items at once"}


def routes() -> set[tuple[str, str]]:
    return {
        (method, route.path)
        for route in main.app.routes
        if isinstance(route, APIRoute)
        for method in route.methods - {"HEAD", "OPTIONS"}
    }


def tool_names() -> set[str]:
    return {t.name for t in asyncio.run(mcp.list_tools())}


def test_every_route_has_an_mcp_tool():
    missing = routes() - ROUTE_TOOLS.keys() - NO_TOOL.keys()
    assert not missing, f"Give these an MCP tool in mcp_server/tools.py: {sorted(missing)}"


def test_the_tools_named_exist():
    assert set(ROUTE_TOOLS.values()) | COMBINED.keys() <= tool_names()


def test_every_tool_is_accounted_for():
    assert tool_names() <= set(ROUTE_TOOLS.values()) | COMBINED.keys()


def test_nothing_listed_is_stale():
    assert (ROUTE_TOOLS.keys() | NO_TOOL.keys()) <= routes()


def test_every_tool_says_what_it_does_to_data():
    for tool in asyncio.run(mcp.list_tools()):
        assert tool.description, tool.name
        assert tool.annotations is not None and tool.annotations.readOnlyHint is not None, tool.name

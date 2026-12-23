# Omlete over MCP

Another agent (Claude Desktop, Claude Code, claude.ai, or any MCP client) can do everything a person can do in the Omlete web and iOS apps, on the same household data, through the MCP server in `server/mcp_server/`. Alex asked for it on 23 Dec 2026: "control everything we can do from the interface through another agent that can connect via MCP", with feature parity with the web and iOS apps as the bar.

## Connecting

The API serves it at `/mcp` (Streamable HTTP). It answers only requests carrying the household's token, and answers 503 to everything while `MCP_TOKEN` is unset, so deploying the code opens nothing.

1. Set `MCP_TOKEN` on the `omlete-api` service in Railway (project `courageous-enjoyment`) to a long random string, e.g. `openssl rand -hex 32`.
2. Point the client at `https://omlete-api-production.up.railway.app/mcp` with the header `Authorization: Bearer <token>`.

```bash
# Claude Code
claude mcp add --transport http omlete https://omlete-api-production.up.railway.app/mcp \
  --header "Authorization: Bearer $OMLETE_MCP_TOKEN"
```

A client that can't send headers can put the token in the URL instead: `.../mcp?token=<token>`. The API hides it from its own access log, but Railway's edge logs and the client's settings may keep the URL, so prefer the header.

For an agent on your own machine there is also stdio, which needs no token or database credentials because every tool is a request to the API:

```bash
cd server && .venv/bin/python -m mcp_server --api https://omlete-api-production.up.railway.app
```

`--local` runs the API inside that process instead, on whatever `DB_URI` (or `DB_USER`/`DB_PASS`) points at, which in `server/.env` can be production. Under stdio a client that cancels a call also cancels the work, so a timed-out `plan_week` or Chef reply is lost; over HTTP it carries on in the server.

## How it works

Each tool is one thing a person does in the apps, named for that (`plan_day`, `tick_items`, `make_week_list`), and is made of requests to the same `/api` routes the apps call. Mounted in the API, the requests go straight into the FastAPI app in memory (`httpx.ASGITransport`), carrying the host the agent reached, so routes that build URLs from their request (Google's calendar callback) build the real one. Nothing in `mcp_server/` touches the database.

`tests/test_mcp_parity.py` maps every API route to its tool. A new route fails it until it gets a tool, or a reason it has none, so a feature added to the apps can't be missing from MCP by accident. Today the only routes without a tool are Google's sign-in callback (the person's own consent in their browser) and a phone registering its push token.

Every tool is annotated read-only, additive, idempotent change, removal, or reaching outside Omlete (models, web pages, fal.ai, Google), so a client can decide what to confirm.

## Tools

| Area | Tools |
|---|---|
| Home | `get_home` |
| Recipes (Explore) | `list_recipes`, `get_recipe`, `get_recipe_photo`, `create_recipe_from_description`, `import_recipe_from_link`, `create_recipe_from_photos`, `check_recipe_job`, `update_recipe`, `rate_recipe`, `delete_recipe`, `set_ingredient_on_lists`, `generate_recipe_photo`, `list_units` |
| Lists (Plan, Shop) | `list_lists`, `get_list`, `create_list`, `rename_list`, `delete_list`, `duplicate_list`, `add_meal_to_list`, `remove_meal_from_list`, `set_meal_cooked`, `plan_day`, `add_items`, `suggest_aisle`, `update_item`, `tick_items`, `remove_item`, `reorder_items` |
| Chef's week | `get_week_plan`, `plan_week`, `make_week_list`, `skip_week` |
| Discover | `list_suggestions`, `refresh_suggestions`, `add_suggestions`, `save_suggestion`, `set_suggestion`, `clear_suggestions` |
| Cook and memory | `log_meal`, `list_preferences`, `remember_preference`, `forget_preference` |
| Settings | `get_settings`, `set_aisles`, `set_plan_settings`, `set_weekly_plan`, `get_calendar`, `get_busy_times`, `get_calendar_connect_link`, `set_calendar_settings`, `disconnect_calendar` |
| Chef | `ask_chef`, `list_chef_chats`, `get_chef_chat`, `undo_change` |

The server's own instructions (`INSTRUCTIONS` in `mcp_server/tools.py`) explain Omlete's ideas to the agent: recipes, lists with meals, items and aisles, week lists, Chef, and how changes work.

## Decisions

| Decision | Why |
|---|---|
| Tools call the API routes rather than `services/` | The routes are what the apps call, so an agent gets exactly what a person gets: the same validation, answers and side effects (analytics, pushes, Chef's memory). A lot of behaviour lives in the routes themselves (recipe jobs, suggestion saves, the calendar), so calling services would mean copying it. The same code then works in memory and over the network (`--api`). |
| One tool per thing a person does, not one per route | Agents choose tools by intent. Some tools gather several reads the way a screen does (`get_home`, `get_week_plan`, `get_settings`), `add_items` and `tick_items` take many items in one call as Quick add and the shop do, and `log_meal` does everything finishing Cook does (the meal for Chef, the recipe's rating, the meal's Cooked tick). |
| Recipe creation starts the iOS app's recipe job and waits up to 45 seconds, then answers a `job_key` for `check_recipe_job` | Making a recipe takes a minute or two, and many MCP clients give up on a call after about a minute. The job keeps running in the server whatever happens to the call, so nothing is lost or made twice. |
| Answers are shaped for an agent: lists group items by aisle in shop order with each item's meals, recipes number their ingredients, Chef chats are trimmed to who said what and what changed | Less to read and fewer follow-up calls, which is the cognitive-load half of the principle applied to the agent. |
| Changes apply at once with no confirm, as in the apps; the few that can't be taken back (deleting a recipe or list, skipping a week, disconnecting the calendar) are named as permanent in the instructions and annotated destructive | The apps hold those behind a few seconds of Undo; an agent's call is final, so it should only make them when asked. Chef's own changes and `make_week_list` answer an `undo` id for `undo_change`. |
| A shared token (`MCP_TOKEN`), not OAuth, and off until it is set | Omlete has no accounts: one household, and the API itself has no auth. A token keeps strangers off the agent surface at no cost to the household. The SDK's DNS-rebinding Host check is off because it refuses the API's real domain; the token is the guard. |
| Stateless Streamable HTTP with JSON answers | Each call stands alone, so any API instance behind Railway's proxy answers it and a deploy drops no sessions. |
| `ask_chef` is a tool | Talking to Chef is part of the app. An outside agent can hand Chef a request in the household's words, and the chat shows in Past chats like any other. |

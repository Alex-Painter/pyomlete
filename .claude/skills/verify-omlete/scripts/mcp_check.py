"""Drive Omlete over MCP as another agent would, through the real HTTP endpoint.

    server/.venv/bin/python mcp_check.py <api-url> <token> <evidence-dir>

Connects to <api-url>/mcp with the official MCP client, checks the token is
required, then does what a person does in the apps: makes a week list, plans
its days, adds and ticks items, rates and logs a meal, tells Chef a taste and
drops an idea in Discover. Every call and its answer go to transcript.json in
the evidence dir, and the last line printed is the list's id, for the browse
step that shows the same list in the web app. Needs `seed` first (the Verify
Fixture recipes and the cached aisle for milk); no API keys.
"""

import asyncio
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

API, TOKEN, EVIDENCE = sys.argv[1].rstrip("/"), sys.argv[2], Path(sys.argv[3])
transcript: list[dict] = []
failures: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        failures.append(what)


async def check_the_token_is_required() -> None:
    init = {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "verify", "version": "1"}},
    }
    headers = {"accept": "application/json, text/event-stream"}
    async with httpx.AsyncClient() as http:
        r = await http.post(f"{API}/mcp", json=init, headers=headers)
        check(r.status_code == 401, f"no token is refused (got {r.status_code})")
        r = await http.post(f"{API}/mcp", json=init, headers={**headers, "authorization": "Bearer wrong"})
        check(r.status_code == 401, f"a wrong token is refused (got {r.status_code})")


async def main() -> None:
    await check_the_token_is_required()
    http = httpx.AsyncClient(headers={"authorization": f"Bearer {TOKEN}"}, timeout=120)
    async with streamable_http_client(f"{API}/mcp", http_client=http) as (read, write, _):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            check(init.serverInfo.name == "Omlete", "the server says it is Omlete")
            check("Omlete" in (init.instructions or ""), "the server sends its instructions")
            tools = (await session.list_tools()).tools
            check(len(tools) >= 50, f"{len(tools)} tools listed")
            transcript.append({"tools": [t.name for t in tools]})

            async def call(tool: str, expect_error: bool = False, **args):
                result = await session.call_tool(tool, args)
                text = "".join(c.text for c in result.content if c.type == "text")
                out = result.structuredContent if result.structuredContent is not None else text
                transcript.append({"tool": tool, "arguments": args, "is_error": result.isError, "answer": out})
                check(result.isError == expect_error, f"{tool} {'refused' if expect_error else 'answered'}")
                return out

            await call("get_home")
            found = await call("list_recipes", query="Verify Fixture Shakshuka")
            check(found["total"] == 1, "list_recipes finds the seeded Shakshuka")
            shakshuka = found["recipes"][0]["id"]

            monday = date.today() + timedelta(days=7 - date.today().weekday())
            week = await call("create_list", name="MCP verify week", week_start=monday.isoformat())
            list_id = week["id"]
            week = await call("plan_day", list_id=list_id, day=monday.isoformat(), recipe_id=shakshuka)
            check(week["days"][0]["recipe"] == "Verify Fixture Shakshuka", "Monday holds the Shakshuka")
            check(bool(week["aisles"]), "its ingredients are on the list")
            tuesday = (monday + timedelta(days=1)).isoformat()
            await call("plan_day", list_id=list_id, day=tuesday, meal_text="Leftovers")
            wednesday = (monday + timedelta(days=2)).isoformat()
            await call("plan_day", list_id=list_id, day=wednesday, eating_out=True)
            await call("plan_day", expect_error=True, list_id=list_id, day="2001-01-01", meal_text="Soup")

            added = await call(
                "add_items", list_id=list_id,
                items=[{"name": "milk", "amount": 2, "unit": "l"}, {"name": "birthday candles", "aisle": "Household"}],
            )
            aisles = {i["name"]: i["aisle"] for i in added["added"]}
            check(aisles == {"milk": "Dairy & Eggs", "birthday candles": "Household"}, f"items filed in aisles {aisles}")
            milk = added["added"][0]["id"]
            await call("update_item", list_id=list_id, item_id=milk, name="oat milk")
            ticked = await call("tick_items", list_id=list_id, item_ids=[milk])
            check("oat milk" not in ticked["still_to_get"], "oat milk is ticked off")

            await call("rate_recipe", recipe_id=shakshuka, stars=5)
            await call("set_meal_cooked", list_id=list_id, recipe_id=shakshuka)
            await call("log_meal", recipe_id=shakshuka, rating=5)
            await call("remember_preference", subject="mushrooms", stance="never")
            prefs = await call("list_preferences")
            check(any(p["subject"] == "mushrooms" for p in prefs["preferences"]), "Chef remembers no mushrooms")
            await call(
                "add_suggestions",
                suggestions=[{"title": "MCP verify idea: miso aubergine", "reason": "Added by the verify agent"}],
            )
            settings = await call("get_settings")
            check(bool(settings["aisles"]), "settings read back")

            final = await call("get_list", list_id=list_id)
            transcript.append({"final_list": final})

    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "transcript.json").write_text(json.dumps(transcript, indent=2, default=str))
    print(f"transcript: {EVIDENCE / 'transcript.json'}")
    if failures:
        print(f"FAIL {len(failures)} check(s)")
        sys.exit(1)
    print("PASS all MCP checks")
    print(list_id)


asyncio.run(main())

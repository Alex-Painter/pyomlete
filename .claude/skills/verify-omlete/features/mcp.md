# MCP: another agent drives Omlete

The API serves Omlete's MCP tools at `/mcp` behind `MCP_TOKEN` (`docs/MCP.md`), so an agent can do everything a person can in the apps. `up` starts the API with `MCP_TOKEN=omlete-verify-mcp` unless you export another.

## Sub-features

- The token: no token or a wrong one is refused with 401; with `MCP_TOKEN` unset the endpoint answers 503.
- Initialise, the server's instructions and the tool list (57 tools).
- A week list made, planned (a recipe, a typed meal, a night out), filled (items filed in their aisles), shopped (ticked), cooked and logged, all over MCP.
- A taste told to Chef, an idea dropped in Discover, settings read back.
- What the agent did shows in the web app.

## How to get to it (user POV)

An MCP client (Claude Desktop, Claude Code, claude.ai) pointed at `http://127.0.0.1:8000/mcp` with `Authorization: Bearer omlete-verify-mcp`. The person then sees the agent's changes in the web app like any other.

## Driving it with omlete-verify browse

```bash
$V seed                     # the Verify Fixture recipes and milk's cached aisle
$V mcp                      # PASS/FAIL per check; transcript.json in verify-artifacts/<stamp>-mcp/; last line is the list id
L=<that id>
$V browse / --expect "MCP verify week" --click-link "MCP verify week" \
  --expect "Leftovers" --expect "Verify Fixture Shakshuka" --label mcp-list-desktop
$V browse /settings --expect "mushrooms" --label mcp-settings
$V browse /discover --expect "MCP verify idea: miso aubergine" --label mcp-discover
OMLETE_VERIFY_PHONE=1 $V browse /list/$L --expect "On Monday already" \
  --click-button "List" --expect "birthday candles" --label mcp-list-phone
```

The script is `scripts/mcp_check.py`, using the official MCP client over Streamable HTTP, the transport a real agent uses.

## Gotchas

- The tools that make things with a model (`create_recipe_from_*`, `plan_week`, `refresh_suggestions`, `ask_chef`, `generate_recipe_photo`) need real keys. Without them they are covered by `server/tests/test_mcp_tools.py` with stubbed models only; report them as unreachable here, not verified.
- The phone week strip shows dots, not meal names, so expect text from the day panel or the List tab.
- Each `$V mcp` run makes another "MCP verify week"; `$V down` clears the DB.

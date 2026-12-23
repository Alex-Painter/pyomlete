"""Omlete's MCP tools over stdio, for an agent on your own machine (docs/MCP.md).

    python -m mcp_server --api https://<omlete-api>   # control a deployed Omlete
    python -m mcp_server --local                      # in this process, on DB_URI

`--api` needs no database credentials: every tool is a request to that API.
`--local` reads and writes whatever DB_URI (or DB_USER/DB_PASS) points at,
which in server/.env can be production.
"""

import argparse
import asyncio
import os


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m mcp_server", description=__doc__.split("\n\n")[0])
    where = parser.add_mutually_exclusive_group(required=not os.environ.get("OMLETE_API_URL"))
    where.add_argument("--api", default=os.environ.get("OMLETE_API_URL"), help="A deployed Omlete API's URL")
    where.add_argument("--local", action="store_true", help="Run the API in this process, on DB_URI")
    args = parser.parse_args()

    from mcp_server import api, mcp

    if args.local:
        asyncio.run(_run_local())
    else:
        api.use_url(args.api)
        mcp.run("stdio")


async def _run_local() -> None:
    import main as omlete
    from mcp_server import api, mcp

    # The API's own startup, without the weekly run: that belongs to the deployed server.
    from lib.db import get_motor_client, init_documents

    client = get_motor_client()
    await init_documents(client)
    api.use_app(omlete.app)
    try:
        await mcp.run_stdio_async()
    finally:
        await omlete._end_running_work()
        client.close()


if __name__ == "__main__":
    main()

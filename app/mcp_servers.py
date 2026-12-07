import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import FastMCP
from pydantic import Field
from typing import Annotated, Any

from . import analytics, storage
from .settings import Denied, ROOT, USERS, authenticate, credential, validate_deployment

Credential = Annotated[str, Field(description="Signed Lighthouse request credential containing user ID, role and store.")]
Key = Annotated[str, Field(description="Stable idempotency key. Reuse it for retries of the same action.")]
PROFILES = {"analytics": 8101, "reports": 8102, "notifications": 8103}


def make_server(profile, host="127.0.0.1", port=None):
    validate_deployment()
    storage.initialize()
    server = FastMCP(f"{profile}-server", host=host, port=port or PROFILES[profile], stateless_http=True, json_response=True)

    if profile == "analytics":
        @server.tool()
        def list_tables(request: Credential) -> dict[str, Any]:
            """[read] List the approved analytics views and their visible columns."""
            identity = authenticate(request)
            return {"tables": analytics.catalog(), "stores": list(identity.stores)}

        @server.tool()
        def describe_table(request: Credential, table: str, access_token: str | None = None) -> dict[str, Any]:
            """[read] Inspect one analytics view. Customer columns require a short-lived owner grant."""
            identity = authenticate(request)
            personal = bool(access_token and identity.role == "owner" and authenticate(access_token, "personal-data") == identity)
            columns = analytics.catalog(personal).get(table)
            if not columns:
                raise Denied("Choose a table returned by list_tables, or request an owner grant for customers.")
            return {"table": table, "columns": columns, "stores": list(identity.stores)}

        @server.tool()
        async def run_query(request: Credential, sql: str, parameters: list[str | int | float | None] | None = None,
                      stores: list[str] | None = None, access_token: str | None = None) -> dict[str, Any]:
            """[read] Run one SQLite SELECT over scoped views, with bound parameters, a 200-row cap and a timeout."""
            return await asyncio.to_thread(analytics.query, authenticate(request), sql, parameters or [], stores or [], access_token)

    if profile == "reports":
        @server.tool()
        def list_reports(request: Credential) -> dict[str, Any]:
            """[read] List reports saved by the signed-in user in their current role and store."""
            return {"reports": storage.list_reports(authenticate(request))}

        @server.tool()
        def save_report(request: Credential, title: str, plan: dict, answer: dict, proof: str, key: Key) -> dict[str, Any]:
            """[write] Save a signed, verified analytical answer as a report. POS records are read-only."""
            return storage.save_report(authenticate(request), title, plan, answer, proof, key)

        @server.tool()
        def schedule_report(request: Credential, report_id: str, trigger: str, key: Key) -> dict[str, Any]:
            """[write, owner] Run a report after day_closed or week_started sandbox events."""
            return storage.schedule(authenticate(request), report_id, trigger, key)

        @server.tool()
        def cancel_schedule(request: Credential, schedule_id: str, key: Key) -> dict[str, Any]:
            """[write, owner] Cancel a report schedule owned by the caller."""
            return storage.cancel(authenticate(request), schedule_id, key)

        @server.tool()
        def mark_old_definition(request: Credential, report_id: str, key: Key) -> dict[str, Any]:
            """[write, owner] Flag a report that used a definition with an older version."""
            return storage.mark_stale(authenticate(request), report_id, key)

        @server.tool()
        def update_definition(request: Credential, metric: str, key: Key, rule: str | None = None,
                              formula: str | None = None, label: str | None = None, unit: str | None = None) -> dict[str, Any]:
            """[write, owner] Publish a new version of a supported metric and flag affected saved reports."""
            return storage.update_definition(authenticate(request), metric, rule, key, formula, label, unit)

    if profile == "notifications":
        @server.tool()
        def send_notification(request: Credential, recipient: str, kind: str, key: Key, approval: str,
                              report_id: str | None = None, payload: dict | None = None) -> dict[str, Any]:
            """[approval-required] Deliver once to a mock mailbox. External reports need an owner-signed snapshot approval."""
            return storage.mock_send(authenticate(request), recipient, kind, key, approval, report_id, payload)

        @server.tool()
        def list_notifications(request: Credential) -> dict[str, Any]:
            """[read] List deliveries addressed to the caller. The owner can also see external delivery records."""
            return {"notifications": storage.inbox(authenticate(request))}

    return server


class Gateway:
    def __init__(self, sessions):
        self.sessions = sessions

    @classmethod
    @asynccontextmanager
    async def open(cls, profiles=PROFILES):
        async with AsyncExitStack() as stack:
            sessions = {}
            for profile in profiles:
                url = os.getenv(f"LIGHTHOUSE_{profile.upper()}_MCP")
                if url:
                    streams = await stack.enter_async_context(streamable_http_client(url))
                else:
                    args = StdioServerParameters(command=sys.executable, args=["-m", "app.mcp_servers", profile],
                                                 cwd=ROOT, env={k: v for k, v in os.environ.items() if k.startswith("LIGHTHOUSE_")})
                    streams = await stack.enter_async_context(stdio_client(args))
                reader, writer = streams[:2]
                session = await stack.enter_async_context(ClientSession(reader, writer))
                await session.initialize()
                sessions[profile] = session
            yield cls(sessions)

    async def call(self, profile, tool, identity, **arguments) -> dict[str, Any]:
        reply = await self.sessions[profile].call_tool(tool, {"request": credential(identity), **arguments})
        if reply.isError:
            text = next((item.text for item in reply.content if item.type == "text"), "The MCP request failed.")
            raise Denied(text.split("Error executing tool " + tool + ": ", 1)[-1])
        result = reply.structuredContent
        if result is None and len(reply.content) == 1 and reply.content[0].type == "text":
            try:
                result = json.loads(reply.content[0].text)
            except ValueError:
                pass
        if not isinstance(result, dict):
            raise RuntimeError(f"{profile} returned no object for {tool}.")
        return result


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("profile", choices=[*PROFILES, "token"])
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int)
    parser.add_argument("--user", choices=USERS, default="rao")
    args = parser.parse_args()
    if args.profile == "token":
        print(credential(USERS[args.user], ttl=600))
    else:
        make_server(args.profile, args.host, args.port).run(transport=args.transport)

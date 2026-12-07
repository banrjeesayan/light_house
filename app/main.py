import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager, suppress
import hmac
import json
import logging
import os
from pathlib import Path
import uuid

from fastapi import Depends, FastAPI, HTTPException, Request as HTTPRequest, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from pydantic import BaseModel, Field

from . import memory, planning, storage
from .events import daily, event_loop
from .graph import Request, analytics_graph, build_graph
from .mcp_servers import Gateway
from .metrics import INPUTS
from .seed import seed
from .settings import ACCOUNTANT, AS_OF, DATA, STORES, USERS, Denied, Identity, authenticate, credential, login_code, require_owner, validate_deployment
from .vector_memory import open_index

log = logging.getLogger(__name__)
STATIC = Path(__file__).resolve().with_name("static")
SESSION_COOKIE = "lighthouse_session"


@asynccontextmanager
async def lifespan(app):
    validate_deployment()
    seed(DATA / "sandbox.sqlite")
    storage.initialize()
    with open_index(DATA / "memory_vectors") as episode_index:
        await asyncio.to_thread(memory.sync_index, episode_index)
        async with Gateway.open() as gateway, AsyncSqliteSaver.from_conn_string(str(DATA / "threads.sqlite")) as saver:
            app.state.gateway = gateway
            app.state.saver = saver
            app.state.episode_index = episode_index
            app.state.graph = build_graph(gateway, saver, episode_index)
            app.state.analytics = analytics_graph(gateway)
            app.state.locks = defaultdict(asyncio.Lock)
            worker = asyncio.create_task(event_loop(gateway, app.state.analytics))
            try:
                yield
            finally:
                worker.cancel()
                with suppress(asyncio.CancelledError):
                    await worker


app = FastAPI(title="Insights Copilot", lifespan=lifespan)
app.mount("/assets", StaticFiles(directory=STATIC, check_dir=False), name="assets")


@app.exception_handler(Denied)
async def denied_handler(request, error):
    return JSONResponse({"detail": str(error)}, 403)


def actor(request: HTTPRequest):
    token = request.cookies.get(SESSION_COOKIE)
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        token = authorization[7:]
    try:
        return authenticate(token, "session")
    except Denied as error:
        raise HTTPException(401, str(error)) from error


def fixture_mode():
    return os.getenv("LIGHTHOUSE_MODE") != "production"


@app.get("/", include_in_schema=False)
@app.get("/overview", include_in_schema=False)
@app.get("/reports", include_in_schema=False)
@app.get("/memory", include_in_schema=False)
async def index():
    frontend = STATIC / "index.html"
    if not frontend.is_file():
        raise HTTPException(503, "Build the React UI with npm --prefix app/frontend run build.")
    return FileResponse(frontend, headers={"Cache-Control": "no-cache"})


@app.get("/api/health")
async def health():
    return {"status": "ready"}


@app.get("/api/demo")
async def demo():
    return {"enabled": fixture_mode(), "accounts": [{"id": person.user_id, "name": person.name, "role": person.role,
              "store": person.store_id} for person in USERS.values()], "as_of": AS_OF.isoformat()}


class Login(BaseModel):
    user_id: str
    passcode: str = Field(max_length=200)


@app.post("/api/session")
async def sign_in(body: Login, response: Response):
    user = USERS.get(body.user_id)
    proof = login_code(body.user_id) if user else None
    if not proof or not hmac.compare_digest(body.passcode.encode(), proof.encode()):
        raise HTTPException(401, "Account or passcode is incorrect.")
    token = credential(user, "session", 8 * 60 * 60)
    response.set_cookie(SESSION_COOKIE, token, max_age=8 * 60 * 60, httponly=True, secure=not fixture_mode(),
                        samesite="strict")
    return profile(user)


@app.delete("/api/session")
async def sign_out(response: Response):
    response.delete_cookie(SESSION_COOKIE, secure=not fixture_mode(), httponly=True, samesite="strict")
    return {"signed_out": True}


def profile(user):
    return {"user_id": user.user_id, "name": user.name, "role": user.role, "store_id": user.store_id,
            "stores": list(user.stores), "demo": fixture_mode(), "as_of": AS_OF.isoformat()}


@app.get("/api/session")
async def session(user: Identity = Depends(actor)):
    return profile(user)


def config(thread_id):
    return {"configurable": {"thread_id": thread_id}}


def preview(state):
    values = state.values
    return {"answer": values.get("answer"), "message": values.get("message"), "action": values.get("action_result"),
            "memory": values.get("retrieved"), "context": values.get("context"),
            "clarification": values.get("route") == "clarify",
            "approval": state.interrupts[0].value if state.interrupts else None}


class Turn(BaseModel):
    thread_id: str | None = None
    question: str = Field(default="", max_length=800)
    action: str = Field(default="chat", pattern="^(chat|share|save|schedule)$")
    report_id: str = Field(default="", max_length=40)
    title: str = Field(default="", max_length=100)
    recipient: str = Field(default="", max_length=160)
    trigger: str = Field(default="", max_length=30)


class Approval(BaseModel):
    approval_id: str = Field(max_length=50)
    approved: bool


def sse(name, value):
    return f"event: {name}\ndata: {json.dumps(value, ensure_ascii=False, separators=(',', ':'))}\n\n"


async def execute_turn(user, thread_id, context, input, approval_id=None):
    async with app.state.locks[user.namespace]:
        try:
            memory.open_thread(user, thread_id)
            graph = app.state.graph
            state = await graph.aget_state(config(thread_id))
            pending = state.interrupts[0].value if state.interrupts else None
            yield sse("thread", {"thread_id": thread_id})
            if approval_id and (not pending or pending["id"] != approval_id):
                if state.values.get("delivery_key") == approval_id:
                    yield sse("complete", preview(state))
                    return
                raise Denied("This approval is no longer pending.")
            if not approval_id and pending:
                yield sse("complete", preview(state))
                return
            async for payload in graph.astream(input, config(thread_id), context=context, stream_mode="custom", subgraphs=True):
                _, update = payload
                yield sse("progress", update)
            yield sse("complete", preview(await graph.aget_state(config(thread_id))))
        except Denied as error:
            yield sse("error", {"detail": str(error)})
        except Exception:
            log.exception("Copilot thread execution failed")
            yield sse("error", {"detail": "The copilot could not finish this run. Try again."})


def stream(response):
    return StreamingResponse(response, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/chat")
async def chat(body: Turn, user: Identity = Depends(actor)):
    if body.action == "chat" and not body.question.strip():
        raise HTTPException(422, "Enter a question first.")
    async with app.state.locks[user.namespace]:
        thread_id = memory.open_thread(user, body.thread_id, create=body.thread_id is None)
    request = Request(user, body.question, body.action, body.report_id, body.recipient, body.title, body.trigger)
    return stream(execute_turn(user, thread_id, request, {"turn": uuid.uuid4().hex}))


@app.post("/api/threads/{thread_id}/approval")
async def approval(thread_id: str, body: Approval, user: Identity = Depends(actor)):
    require_owner(user)
    memory.open_thread(user, thread_id)
    return stream(execute_turn(user, thread_id, Request(user), Command(resume=body.approved), body.approval_id))


@app.get("/api/threads/{thread_id}")
async def get_thread(thread_id: str, user: Identity = Depends(actor)):
    memory.open_thread(user, thread_id)
    return preview(await app.state.graph.aget_state(config(thread_id)))


@app.get("/api/reports")
async def reports(user: Identity = Depends(actor)):
    result = await app.state.gateway.call("reports", "list_reports", user)
    deliveries = await app.state.gateway.call("notifications", "list_notifications", user)
    return {**result, "schedules": storage.schedules(user), "notifications": deliveries["notifications"],
            "runs": [run for run in storage.run_results(user) if not run["schedule_id"].startswith("delivery:")],
            "accountant": ACCOUNTANT if user.role == "owner" else None}


class Key(BaseModel):
    key: str = Field(min_length=8, max_length=120)


@app.post("/api/schedules/{schedule_id}/cancel")
async def cancel(schedule_id: str, body: Key, user: Identity = Depends(actor)):
    return await app.state.gateway.call("reports", "cancel_schedule", user, schedule_id=schedule_id, key=body.key)


class DefinitionEdit(Key):
    rule: str | None = None
    formula: str | None = Field(default=None, max_length=180)
    label: str | None = Field(default=None, max_length=50)
    unit: str | None = None


@app.get("/api/definitions")
async def glossary(user: Identity = Depends(actor)):
    return {"definitions": storage.definitions(), "history": storage.definitions(history=True),
            "rules": storage.RULES if user.role == "owner" else None,
            "formula_inputs": list(INPUTS) if user.role == "owner" else []}


@app.post("/api/definitions/{metric}")
async def define(metric: str, body: DefinitionEdit, user: Identity = Depends(actor)):
    return await app.state.gateway.call("reports", "update_definition", user, metric=metric, **body.model_dump(exclude_none=True))


@app.post("/api/personal-data-grant")
async def personal_data_grant(user: Identity = Depends(actor)):
    require_owner(user)
    return {"access_token": credential(user, "personal-data", 300), "expires_in": 300}


class Preferences(BaseModel):
    currency: str = "INR"
    week_start: str = "Monday"
    fiscal_start: str = "April"
    stores: list[str] = Field(default_factory=list, max_length=3)


@app.get("/api/memory")
async def get_memory(user: Identity = Depends(actor)):
    async with app.state.locks[user.namespace]:
        threads = []
        for thread_id in memory.thread_ids(user):
            state = await app.state.graph.aget_state(config(thread_id))
            threads.append({"id": thread_id, "context": state.values.get("context"), "pending_approval": bool(state.interrupts)})
        return {"preferences": memory.preferences(user), "episodes": memory.list_memory(user), "threads": threads}


@app.put("/api/memory/preferences")
async def put_preferences(body: Preferences, user: Identity = Depends(actor)):
    return memory.save_preferences(user, body.model_dump())


@app.delete("/api/memory")
async def delete_memory(user: Identity = Depends(actor)):
    async with app.state.locks[user.namespace]:
        for thread_id in memory.thread_ids(user):
            await app.state.saver.adelete_thread(thread_id)
        await asyncio.to_thread(memory.clear_memory, app.state.episode_index, user)
    return {"deleted": True}


class IncomingEvent(BaseModel):
    id: str
    kind: str
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    stores: list[str] = Field(min_length=1, max_length=3)


def queue_event(body):
    try:
        event = storage.enqueue(body.kind, body.date, body.stores, body.id)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {"id": event["id"], "status": event["status"], "duplicate": event["duplicate"]}


@app.post("/api/sandbox/events", status_code=202)
async def receive_event(body: IncomingEvent, request: HTTPRequest):
    expected = os.getenv("LIGHTHOUSE_EVENT_KEY", "sandbox-local-events" if fixture_mode() else "")
    if not expected or not hmac.compare_digest(request.headers.get("x-sandbox-key", "").encode(), expected.encode()):
        raise HTTPException(403, "Request a signed sandbox event credential.")
    return queue_event(body)


@app.post("/api/demo/events", status_code=202)
async def demo_event(body: IncomingEvent, user: Identity = Depends(actor)):
    if not fixture_mode():
        raise HTTPException(404)
    require_owner(user)
    return queue_event(body)


@app.get("/api/overview")
async def overview(store: str = "", user: Identity = Depends(actor)):
    suffix = f" store {store.upper()}" if store else ""
    if store and store.upper() not in STORES:
        raise Denied("Choose one of the three sandbox stores.")
    queries = (
        "Sales last week versus the week before", "Gross margin last week versus the week before",
        "Bill volume last week versus the week before", "Discounts last week versus the week before",
    )
    preferences = {**memory.preferences(user), "stores": []}
    plans = [planning.plan_from_question(question + suffix, user, preference=preferences)[0] for question in queries]
    graph = app.state.analytics
    outputs = await asyncio.gather(*(graph.ainvoke({"plan": plan}, context=Request(user, allow_hosted_analysis=False)) for plan in plans))
    watch = await daily(app.state.gateway, user, plans[0]["stores"], "2026-11-29")
    return {"metrics": [item["answer"] for item in outputs], "watch": watch, "stores": plans[0]["stores"],
            "as_of": AS_OF.isoformat()}

import asyncio
from dataclasses import dataclass
import operator
import re
from typing import Annotated, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Send, interrupt

from . import memory, planning, storage
from .queries import Query
from .query_agents import QueryBatch, draft_queries, review_queries
from .settings import ACCOUNTANT, Denied, Identity, fingerprint, require_owner, seal
from .worker import analyse


@dataclass(frozen=True)
class Request:
    identity: Identity
    question: str = ""
    action: str = "chat"
    report_id: str = ""
    recipient: str = ""
    title: str = ""
    trigger: str = ""
    allow_hosted_analysis: bool = True


class AnalyticsState(TypedDict, total=False):
    plan: planning.Plan
    proposed: QueryBatch
    checked: dict[str, Query]
    results: Annotated[dict, operator.or_]
    answer: dict


class QueryJob(TypedDict, total=False):
    plan: planning.Plan
    part: str
    checked: Query


class State(TypedDict, total=False):
    turn: str
    plan: planning.Plan | None
    answer: dict | None
    previous_plan: planning.Plan
    last_answer: dict
    context: dict
    clues: str
    message: str
    route: str
    retrieved: dict | None
    share: dict | None
    intent: dict | None
    action_result: dict | None
    delivery_key: str | None


def progress(stage, message):
    get_stream_writer()({"stage": stage, "message": message})


def analytics_graph(gateway):
    async def draft(state: AnalyticsState, runtime: Runtime[Request]):
        batch, source = await draft_queries(state["plan"], allow_hosted=runtime.context.allow_hosted_analysis)
        progress("query_writer", f"The query writer drafted {len(batch.queries)} statements using {source}.")
        return {"proposed": batch}

    async def verify(state: AnalyticsState, runtime: Runtime[Request]):
        queries, source, recovered = await review_queries(
            state["plan"], state["proposed"], allow_hosted=runtime.context.allow_hosted_analysis,
        )
        progress("query_verifier", f"The query verifier reviewed the draft using {source}.")
        if recovered:
            progress("query_revised", f"Used checked templates for {len(recovered)} rejected or missing statements.")
        return {"checked": queries}

    async def execute(job: QueryJob, runtime: Runtime[Request]):
        checked, part = job["checked"], job["part"]
        query = await gateway.call("analytics", "run_query", runtime.context.identity, sql=checked.sql,
                                   parameters=list(checked.parameters), stores=job["plan"]["stores"])
        progress("verified", f"Verified and ran {part.replace('_', ' ')}.")
        return {"results": {part: query}}

    def dispatch(state):
        return [Send("execute", {"plan": state["plan"], "part": part, "checked": query})
                for part, query in state["checked"].items()]

    async def explain(state, runtime: Runtime[Request]):
        progress("tie_out", "Checking independently recorded close totals.")
        ordered = {part: state["results"][part] for part in planning.parts(state["plan"])}
        return {"answer": await analyse(state["plan"], ordered, allow_hosted=runtime.context.allow_hosted_analysis)}

    graph = StateGraph(AnalyticsState, context_schema=Request)
    graph.add_node("query_writer", draft)
    graph.add_node("query_verifier", verify)
    graph.add_node("execute", execute)
    graph.add_node("explain", explain)
    graph.add_edge(START, "query_writer")
    graph.add_edge("query_writer", "query_verifier")
    graph.add_conditional_edges("query_verifier", dispatch)
    graph.add_edge("execute", "explain")
    graph.add_edge("explain", END)
    return graph.compile(checkpointer=False)


def build_graph(gateway, saver, episode_index):
    async def save_answer(identity, title, plan, answer, key):
        
        proof = seal("report", {"subject": identity.namespace, "hash": fingerprint([plan, answer])}, 600)
        return await gateway.call("reports", "save_report", identity, title=title, plan=plan, answer=answer,
                                  proof=proof, key=key)

    async def ground(state: State, runtime: Runtime[Request]):
        request = runtime.context
        identity = request.identity
        clean = {"message": "", "answer": None, "plan": None, "retrieved": None, "share": None,
                 "intent": None, "action_result": None, "delivery_key": None, "route": "grounded", "clues": ""}
        try:
            text = request.question.strip()
            q = text.lower()
            action = request.action
            recipient = request.recipient.strip().lower()
            if action == "chat" and re.search(r"^(?:please )?(?:share|send|export)\b", q):
                action = "share"
                address = re.search(r"\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b", q)
                recipient = address.group() if address else ACCOUNTANT if "accountant" in q else ""
            if action == "share":
                require_owner(identity)
                if recipient != ACCOUNTANT:
                    raise Denied("Choose an approved recipient. The sandbox accountant is accounts@shreemart.example.")
                if request.report_id:
                    report_id = request.report_id
                elif text and re.search(r"\b(?:sales|margin|discounts?|returns?|bills?|units)\b", q):
                    plan, clarify = planning.plan_from_question(text.replace("email", "send"), identity,
                                                               preference=memory.preferences(identity))
                    if clarify:
                        return {**clean, "message": clarify}
                    progress("plan", "Preparing a verified report for the accountant.")
                    return {**clean, "plan": plan, "route": "analytics",
                            "intent": {"action": "share", "recipient": recipient}}
                elif state.get("last_answer"):
                    report = await save_answer(identity, state["last_answer"]["title"], state["previous_plan"],
                                               state["last_answer"], "share-report:" + state["turn"])
                    report_id = report["id"]
                else:
                    raise Denied("Choose a saved report or ask a question with a measure and period before sharing.")
                return {**clean, "route": "share", "intent": {"action": "share", "recipient": recipient, "report_id": report_id}}
            definition_request = re.fullmatch(r"define (.+?) as (.+)", text, re.IGNORECASE)
            if action == "chat" and definition_request:
                require_owner(identity)
                name, formula = (part.strip() for part in definition_request.groups())
                existing = next((item for item in storage.definitions() if name.lower() in
                                 (item["metric"], item["label"].lower())), None)
                metric = existing["metric"] if existing else "basket" if name.lower() == "average basket value" else "custom"
                basket_preset = re.fullmatch(r"(?:net )?sales(?: (including|excluding) (?:gst|tax))? per (?:completed )?bill[.!]?",
                                             formula, re.IGNORECASE)
                if metric == "basket" and basket_preset:
                    arguments = {"rule": "tax-inclusive" if (basket_preset[1] or "").lower() == "including" else "net"}
                else:
                    arguments = {"formula": formula.lower(), "label": name if metric == "custom" else None}
                definition = await gateway.call("reports", "update_definition", identity, metric=metric, **arguments,
                                                key="definition:" + state["turn"])
                return {**clean, "message": f"Published {definition['label']}, version {definition['version']}.",
                        "clues": state.get("clues", "")}
            if action == "save" or re.search(r"^(?:please )?save\b", q):
                if not state.get("last_answer"):
                    raise Denied("Run an analytics question before saving a report.")
                title = request.title or state["last_answer"]["title"]
                report = await save_answer(identity, title, state["previous_plan"], state["last_answer"], "report:" + state["turn"])
                return {**clean, "message": f"Saved {report['title']}.", "action_result": report}
            if action == "schedule" or re.search(r"^(?:please )?schedule\b", q):
                require_owner(identity)
                trigger = request.trigger or ("week_started" if "monday" in q or "weekly" in q else "day_closed"
                                               if "daily" in q or "close" in q else "")
                if not trigger:
                    raise Denied("Choose after each day close or Monday morning.")
                report_id = request.report_id
                if not report_id:
                    if not state.get("last_answer"):
                        raise Denied("Run an analytics question or select a saved report first.")
                    report = await save_answer(identity, state["last_answer"]["title"], state["previous_plan"],
                                               state["last_answer"], "schedule-report:" + state["turn"])
                    report_id = report["id"]
                schedule = await gateway.call("reports", "schedule_report", identity, report_id=report_id,
                                              trigger=trigger, key="schedule:" + state["turn"])
                return {**clean, "message": "Report schedule saved.", "action_result": schedule}
            progress("grounding", "Checking store permissions and metric definitions.")
            combined = text
            if state.get("clues"):
                combined = f"{text} {state['clues']}"
            plan, clarification = planning.plan_from_question(combined, identity, state.get("previous_plan"),
                                                             memory.preferences(identity))
            if clarification:
                return {**clean, "message": clarification, "clues": memory.clues(combined), "route": "clarify"}
            retrieved = await asyncio.to_thread(memory.retrieve, episode_index, identity, plan)
            progress("plan", f"Planned {len(planning.parts(plan))} checks for {plan['definition']['label'].lower()}.")
            return {**clean, "plan": plan, "retrieved": retrieved, "route": "analytics"}
        except Denied as error:
            return {**clean, "message": str(error), "route": "denied"}

    async def remember(state: State, runtime: Runtime[Request]):
        answer, plan = state["answer"], state["plan"]
        await asyncio.to_thread(memory.episode, episode_index, runtime.context.identity, state["turn"], plan, answer["queries"])
        return {"previous_plan": plan, "last_answer": answer, "context": memory.compact(state.get("context"), plan)}

    async def prepare_share(state: State, runtime: Runtime[Request]):
        intent = state["intent"]
        identity = runtime.context.identity
        report_id = intent.get("report_id")
        if not report_id:
            report = await save_answer(identity, state["answer"]["title"], state["plan"], state["answer"],
                                       "share-report:" + state["turn"])
            report_id = report["id"]
        with storage.database() as db:
            report = storage.report_for(db, identity, report_id)
        return {"share": {"id": "delivery:" + state["turn"], "recipient": intent["recipient"],
                          "report_id": report_id, "title": report["title"], "hash": fingerprint(report["answer"]),
                          "period": report["answer"]["period"], "scope": report["answer"]["scope"]}}

    async def approve(state: State, runtime: Runtime[Request]):
        identity = runtime.context.identity
        require_owner(identity)
        share = state["share"]
        review = {name: share[name] for name in ("id", "recipient", "title", "period", "scope")}
        decision = interrupt({**review, "customer_data": "Excluded", "channel": "Mock email"})
        if decision is not True:
            return {"message": "Sharing declined. The mock mailbox received no report.", "share": None, "answer": None}
        token = seal("external-approval", {"subject": identity.namespace, "recipient": share["recipient"],
                     "report_id": share["report_id"], "hash": share["hash"], "key": share["id"]}, 600)
        delivery = await gateway.call("notifications", "send_notification", identity, recipient=share["recipient"],
                                      kind="external_report", key=share["id"], approval=token, report_id=share["report_id"])
        return {"action_result": delivery, "delivery_key": share["id"],
                "message": f"Report delivered to {share['recipient']} in the mock mailbox.", "share": None, "answer": None}

    graph = StateGraph(State, context_schema=Request)
    graph.add_node("ground", ground)
    graph.add_node("analytics", analytics_graph(gateway))
    graph.add_node("remember", remember)
    graph.add_node("prepare_share", prepare_share)
    graph.add_node("approval", approve)
    graph.add_edge(START, "ground")
    graph.add_conditional_edges("ground", lambda state: state["route"],
                                {"analytics": "analytics", "share": "prepare_share", "grounded": END,
                                 "clarify": END, "denied": END})
    graph.add_edge("analytics", "remember")
    graph.add_conditional_edges("remember", lambda state: "share" if state.get("intent") else "done",
                                {"share": "prepare_share", "done": END})
    graph.add_edge("prepare_share", "approval")
    graph.add_edge("approval", END)
    return graph.compile(checkpointer=saver)

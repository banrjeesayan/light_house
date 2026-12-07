"""Run one live SDK agent on synthetic questions and compare with the verified workflow."""

import asyncio
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from . import planning, storage
from .agents_runtime import run_agent
from .graph import Request, analytics_graph
from .mcp_servers import Gateway
from .settings import AS_OF, USERS


class SingleAgentPlan(BaseModel):
    metric: Literal["sales", "margin", "discounts", "units", "bills", "returns"]
    stores: list[Literal["A", "B", "C"]]
    start: str
    end: str
    prior_start: str | None
    prior_end: str | None
    weekend: bool
    group: str
    parts: list[str]


QUESTIONS = (
    ("manager-b", "Show net sales for last month compared with the previous month, weekends only, by cashier."),
    ("rao", "Why did gross margin drop last week at Stores A and B? Compare it with the week before, by store."),
    ("rao", "Compare returns this financial year with its preceding period for Store C, by product."),
)
INSTRUCTIONS = (
    "You are the only planning agent for a retail analytics copilot. Convert the question to a complete SQL query plan. "
    "Use ISO dates and exclusive end dates. The question determines the period, grouping, weekend filter and requested stores. "
    "Respect the account scope. Include a daily total and a close-ledger tie-out in the parts. "
    "For a margin investigation include store, category, product, cashier and supplier cost comparisons. "
    "Allowed part names are store, category, product, cashier, payment, day, daily, supplier_cost and tie_out. "
    "In the absence of a named comparison period, compare the immediately preceding span of the same length."
)


def differences(observed, expected):
    return {key: {"single_agent": value, "verified": expected[key]}
            for key, value in observed.items()
            if (sorted(value) != sorted(expected[key]) if key in ("stores", "parts") else value != expected[key])}


async def evaluate():
    storage.initialize()
    trace = []
    for user, question in QUESTIONS:
        identity = USERS[user]
        plan, clarification = planning.plan_from_question(question, identity)
        if clarification:
            raise RuntimeError(clarification)
        approved = {**plan, "parts": planning.parts(plan)}
        payload = {"question": question, "as_of": AS_OF.isoformat(), "week_start": "Monday",
                   "financial_year_start_month": 4, "allowed_stores": list(identity.stores)}
        proposal, model = await run_agent("Lighthouse single-agent baseline", SingleAgentPlan, INSTRUCTIONS, payload)
        if proposal is None:
            raise SystemExit("Live baseline unavailable. Configure a working Gemini model key and try again.")
        observed = proposal.model_dump()
        entry = {"question": question, "role": identity.role, "model": model, "single_agent": observed,
                 "differences": differences(observed, approved)}
        if entry["differences"]:
            async with Gateway.open() as gateway:
                progress = {}
                async for mode, update in analytics_graph(gateway).astream(
                    {"plan": plan}, context=Request(identity), stream_mode=["custom", "values"],
                ):
                    if mode == "custom" and update["stage"] in ("query_writer", "query_verifier", "query_revised"):
                        progress[update["stage"]] = update["message"]
                    elif mode == "values" and update.get("answer"):
                        execution = update["answer"]
            entry["verified_workflow"] = {"plan": {key: approved[key] for key in observed},
                                          "value": execution["value"], "previous": execution["previous"],
                                          "tie_out": execution["tie_out"]["status"],
                                          "query_parts": [item["part"] for item in execution["queries"]],
                                          "analysis_worker": execution["runtime"], "progress": progress}
        trace.append(entry)
    return trace


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Write the synthetic evaluation trace as JSON.")
    args = parser.parse_args()
    trace = asyncio.run(evaluate())
    result = json.dumps(trace, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(result)
    else:
        print(result, end="")


if __name__ == "__main__":
    main()

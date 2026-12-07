import asyncio
from datetime import date, timedelta
import logging
import os

from . import planning, storage
from .graph import Request
from .metrics import metric_sql
from .settings import USERS, fingerprint, seal

log = logging.getLogger(__name__)
WATCH = {
    "sales": """SELECT day, ROUND({sales},2) AS sales,
 COUNT(DISTINCT CASE WHEN status='void' THEN bill END) AS voids,
 COUNT(DISTINCT CASE WHEN status='return' THEN bill END) AS returns,
 COUNT(DISTINCT bill) AS lines
 FROM sales s WHERE day BETWEEN ? AND ? GROUP BY day ORDER BY day""",
    "discounts": """SELECT coalesce(t.name,s.cashier) AS cashier, ROUND({discounts},2) AS rate
 FROM sales s LEFT JOIN staff t ON t.store=s.store AND t.cashier=s.cashier
 WHERE s.day=? GROUP BY s.store,s.cashier ORDER BY rate DESC""",
    "store_discount": """SELECT ROUND({discounts},2) AS rate FROM sales s WHERE day=?""",
    "margin": """SELECT category, ROUND({margin},2) AS rate FROM sales s WHERE day=? GROUP BY category ORDER BY rate""",
    "stock": """WITH top_products AS (
 SELECT product, SUM(units) AS units FROM sales WHERE day BETWEEN ? AND ?
 GROUP BY product ORDER BY units DESC LIMIT 5)
 SELECT i.product,i.on_hand,p.units FROM inventory i JOIN top_products p ON p.product=i.product
 WHERE i.day=? AND i.on_hand=0 ORDER BY p.units DESC""",
    "coverage": """SELECT day, expected_shifts, loaded_shifts FROM close_totals WHERE day=?""",
}


def finding(store, title, evidence, severity, question):
    return {"store": store, "title": title, "evidence": evidence, "severity": severity, "question": question}


def watch_queries(definitions):
    formulas = {metric: metric_sql(definitions[metric]) for metric in ("sales", "margin", "discounts")}
    return {key: query.format_map(formulas) for key, query in WATCH.items()}


async def watch_store(gateway, identity, store, stamp, queries, definitions):
    start = (date.fromisoformat(stamp) - timedelta(days=28)).isoformat()
    parameters = {"sales": [start, stamp], "discounts": [stamp], "store_discount": [stamp], "margin": [stamp],
                  "stock": [start, stamp, stamp],
                  "coverage": [stamp]}
    results = await asyncio.gather(*(gateway.call("analytics", "run_query", identity, sql=sql, stores=[store],
                                                  parameters=parameters[key]) for key, sql in queries.items()))
    data = {key: result["rows"] for key, result in zip(queries, results)}
    ledger, sales = data["coverage"], data["sales"]
    current = next((row for row in sales if row["day"] == stamp), None)
    history = [row for row in sales if row["day"] < stamp and
               date.fromisoformat(row["day"]).weekday() == date.fromisoformat(stamp).weekday()]
    notes = []
    if not ledger or ledger[0]["loaded_shifts"] < ledger[0]["expected_shifts"]:
        detail = f"{ledger[0]['loaded_shifts']} of {ledger[0]['expected_shifts']} shifts loaded." if ledger else "No close record received."
        notes.append(finding(store, "Incomplete billing data", detail, 95, "Which shift or import should be reconciled?"))
    if current and history:
        comparable = [row["sales"] for row in history if row["sales"] is not None]
        baseline = sum(comparable) / len(comparable) if comparable else None
        ratio = current["sales"] / baseline if baseline and current["sales"] is not None else None
        if ratio is not None and abs(ratio - 1) > .20:
            notes.append(finding(store, "Sales outside usual range",
                                 f"₹{current['sales']:,.2f} vs ₹{baseline:,.2f} on comparable weekdays ({ratio-1:+.0%}).",
                                 55, "Were trading hours, promotions or data coverage different?"))
        for key, title, severity in (("voids", "Unusual void volume", 90), ("returns", "Unusual return volume", 64)):
            average = sum(row[key] for row in history) / len(history)
            if current[key] >= max(3, average * 2.5):
                notes.append(finding(store, title, f"{current[key]} compared with a baseline of {average:.1f}.",
                                     severity, "Were there till errors, product returns or training changes that day?"))
    discounts = [row for row in data["discounts"] if row["rate"] is not None]
    rate = data["store_discount"][0]["rate"]
    if discounts and rate is not None:
        most = discounts[0]
        if most["rate"] >= max(7, rate * 1.8):
            notes.append(finding(store, "Cashier discount rate", f"{most['cashier']}: {most['rate']:.1f}% vs {rate:.1f}% at this store.",
                                 78, "Were promotions or permitted overrides concentrated on this till?"))
    margins = [row for row in data["margin"] if row["rate"] is not None]
    if margins and margins[0]["rate"] < 15:
        item = margins[0]
        notes.append(finding(store, "Low category margin", f"{item['category']} {definitions['margin']['label'].lower()} measured {item['rate']:.1f}%.",
                             65, "Did the supplier price or product mix change?"))
    for item in data["stock"]:
        notes.append(finding(store, "Top seller out of stock", f"{item['product']} had 0 on hand after {item['units']} net units sold in the watch window.",
                             69, "When is replenishment expected?"))
    queries = [{"part": key, "sql": result["sql"], "parameters": result["params"], "stores": [store]}
               for key, result in zip(queries, results)]
    return {"findings": notes, "evidence": data, "queries": queries}


async def daily(gateway, identity, stores, stamp):
    definitions = {definition["metric"]: definition for definition in storage.definitions()}
    queries = watch_queries(definitions)
    records = await asyncio.gather(*(watch_store(gateway, identity, store, stamp, queries, definitions) for store in stores))
    findings = sorted((item for record in records for item in record["findings"]), key=lambda item: -item["severity"])
    return {"title": "Daily close watch", "period": stamp, "stores": stores, "findings": findings,
            "narrative": " · ".join(f"Store {item['store']}: {item['title']}" for item in findings[:3])
                         if findings else "The standard close checks found no unusual movement.",
            "definition": " ".join(f"{definitions[metric]['label']} v{definitions[metric]['version']}. "
                                   f"{definitions[metric]['description']}" for metric in ("sales", "margin", "discounts"))
                          + " Coverage uses the independent close ledger.",
            "queries": [item for record in records for item in record["queries"]],
            "evidence": {store: record["evidence"] for store, record in zip(stores, records)}}


async def weekly(graph, identity, stores, stamp):
    anchor = date.fromisoformat(stamp)
    suffix = " ".join(f"store {store}" for store in stores)
    plans = [planning.plan_from_question(f"{question} {suffix}", identity, anchor=anchor)[0] for question in
             ("Net sales last week compared with the week before", "Why did gross margin drop last week?")]
    sales, margin = await asyncio.gather(*(graph.ainvoke({"plan": plan}, context=Request(identity)) for plan in plans))
    return {"title": "Weekly owner digest", "period": sales["answer"]["period"], "stores": stores,
            "narrative": f"{sales['answer']['narrative']} {margin['answer']['narrative']}",
            "findings": margin["answer"]["drivers"],
            "answers": [sales["answer"], margin["answer"]],
            "queries": sales["answer"]["queries"] + margin["answer"]["queries"]}


def stored_run(event_id, identity, slot):
    with storage.database() as db:
        row = db.execute("SELECT result FROM runs WHERE event_id=? AND subject=? AND schedule_id=?",
                         (event_id, identity.namespace, slot)).fetchone()
    if row:
        import json
        return json.loads(row["result"])
    return None


async def process_event(gateway, graph, event):
    kind, stamp = event["kind"], event["event_day"]
    for identity in USERS.values():
        stores = [store for store in event["stores"] if store in identity.stores]
        if not stores or (kind == "week_started" and identity.role != "owner"):
            continue
        notification_kind = "daily_note" if kind == "day_closed" else "weekly_digest"
        slot = "delivery:" + notification_kind
        payload = stored_run(event["id"], identity, slot)
        if payload is None:
            payload = await (daily(gateway, identity, stores, stamp) if kind == "day_closed" else weekly(graph, identity, stores, stamp))
            storage.save_run(event["id"], identity, slot, payload)
            payload = stored_run(event["id"], identity, slot)
        key = "event:" + fingerprint([event["id"], identity.namespace, notification_kind])
        token = seal("event-delivery", {"subject": identity.namespace, "key": key, "hash": fingerprint(payload)}, 600)
        await gateway.call("notifications", "send_notification", identity, recipient=identity.user_id,
                           kind=notification_kind, key=key, approval=token, payload=payload)

    identity = USERS["rao"]
    for schedule in storage.schedules(identity):
        if not schedule["active"] or schedule["trigger"] != kind or stored_run(event["id"], identity, schedule["id"]):
            continue
        with storage.database() as db:
            report = storage.report_for(db, identity, schedule["report_id"])
        stores = [store for store in report["plan"]["stores"] if store in event["stores"]]
        if not stores:
            continue
        if report["stale"]:
            result = {"status": "paused", "title": report["title"], "reason": "The metric definition changed. Save a new version to resume."}
        else:
            anchor = (date.fromisoformat(stamp) + timedelta(days=1)).isoformat() if kind == "day_closed" else stamp
            plan = planning.at_event(report["plan"], anchor, stores)
            answer = (await graph.ainvoke({"plan": plan}, context=Request(identity)))["answer"]
            result = {"status": "complete", "title": report["title"], "answer": answer}
        storage.save_run(event["id"], identity, schedule["id"], result)


async def event_loop(gateway, graph):
    while True:
        event = storage.claim_event()
        if event is None:
            await asyncio.sleep(float(os.getenv("LIGHTHOUSE_POLL_SECONDS", "1")))
            continue
        try:
            await process_event(gateway, graph, event)
        except asyncio.CancelledError:
            storage.finish_event(event, "Worker restarted. Event will be retried.")
            raise
        except Exception as error:
            log.exception("Failed to process sandbox event %s", event["id"])
            storage.finish_event(event, type(error).__name__)
        else:
            storage.finish_event(event)

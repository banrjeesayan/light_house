from collections import Counter
import json
import re
import uuid

from .settings import Denied, canonical, scope
from .storage import database, now

CONTEXT_BUDGET = 1600
DEFAULTS = {"currency": "INR", "week_start": "Monday", "fiscal_start": "April", "stores": []}
SAFE_TERMS = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|(?:store|branch|location|outlet|shop) [abc123]|"
    r"all stores|last week|week before|this week|last month|this month|last year|yesterday|"
    r"last 7 days|past 7 days|last financial year|this financial year|last fiscal year|this fiscal year|average basket value|average transaction value|weekend|only|why|drop|dropped|down|by store|by day|"
    r"gross margin|margin|profit|sales|revenue|returns|discounts?|bills?|products?|"
    r"category|cashier|payment|units|fastest|best|compare|vs)\b", re.I
)


def clues(question):
    return " ".join(match.group(0).lower() for match in SAFE_TERMS.finditer(question))[:320]


def preferences(identity):
    with database() as db:
        record = db.execute("SELECT value FROM preferences WHERE subject=?", (identity.namespace,)).fetchone()
    return json.loads(record[0]) if record else DEFAULTS.copy()


def save_preferences(identity, values):
    if values["currency"] != "INR" or values["week_start"] not in ("Monday", "Sunday") or values["fiscal_start"] not in ("April", "January"):
        raise Denied("Choose INR, Monday or Sunday, and an April or January financial year.")
    if values["stores"]:
        values["stores"] = list(scope(identity, values["stores"]))
    with database(write=True) as db:
        db.execute("INSERT OR REPLACE INTO preferences VALUES(?,?)", (identity.namespace, canonical(values)))
    return values


def open_thread(identity, thread_id=None, create=False):
    if thread_id is None:
        thread_id = uuid.uuid4().hex
        create = True
    if not re.fullmatch(r"[0-9a-f]{32}", thread_id):
        raise Denied("Open a thread from your account.")
    with database(write=create) as db:
        if create:
            db.execute("INSERT OR IGNORE INTO threads VALUES(?,?,?)", (thread_id, identity.namespace, now()))
        if not db.execute("SELECT 1 FROM threads WHERE id=? AND subject=?", (thread_id, identity.namespace)).fetchone():
            raise Denied("Open a thread from your account.")
    return thread_id


def thread_ids(identity):
    with database() as db:
        return [row[0] for row in db.execute("SELECT id FROM threads WHERE subject=? ORDER BY last_seen DESC",
                                            (identity.namespace,))]


def sync_index(index):
    """Backfill earlier cases and reconcile the index after an interrupted write or deletion."""
    indexed = index.ids()
    with database() as db:
        cursor = db.execute("SELECT id,subject,plan FROM episodes")
        while batch := cursor.fetchmany(128):
            index.upsert([row for row in batch if row["id"] not in indexed])
            indexed.difference_update(row["id"] for row in batch)
    index.delete_ids(list(indexed))


def episode(index, identity, turn_id, plan, queries):
    scope(identity, plan["stores"])
    question = f"{plan['definition']['label']} by {plan['group']} · {plan['period']} · {' / '.join(plan['stores'])}"
    with database(write=True) as db:
        db.execute("INSERT OR IGNORE INTO episodes VALUES(?,?,?,?,?,?)",
                   (turn_id, identity.namespace, question, canonical(plan), canonical(queries), now()))
        record = db.execute("SELECT id,subject,plan FROM episodes WHERE id=? AND subject=?",
                            (turn_id, identity.namespace)).fetchone()
    if record:
        index.upsert([record])


def retrieve(index, identity, plan):
    stores = set(scope(identity, plan["stores"]))
    matches = index.search(identity.namespace, plan)
    if not matches:
        return None
    placeholders = ",".join("?" for _ in matches)
    with database() as db:
        rows = db.execute(f"SELECT id,question,plan,created FROM episodes WHERE subject=? AND id IN ({placeholders})",
                          (identity.namespace, *(point.id for point in matches)))
        candidates = {row["id"]: row for row in rows}
    for hit in matches:
        row = candidates.get(hit.id)
        if not row:
            continue
        previous = json.loads(row["plan"])
        if previous["metric"] == plan["metric"] and set(previous["stores"]).issubset(stores):
            return {"id": row["id"], "question": row["question"], "created": row["created"],
                    "source": "Qdrant", "similarity": round(hit.score, 4),
                    "status": "possibly outdated; past SQL requires confirmation and was not reused"}
    return None


def list_memory(identity):
    with database() as db:
        rows = db.execute("SELECT * FROM episodes WHERE subject=? ORDER BY rowid DESC LIMIT 100", (identity.namespace,))
        return [{**dict(row), "plan": json.loads(row["plan"]), "queries": json.loads(row["queries"])} for row in rows]


def clear_memory(index, identity):
    with database(write=True) as db:
        for table in ("episodes", "preferences", "threads"):
            db.execute(f"DELETE FROM {table} WHERE subject=?", (identity.namespace,))
    index.delete_subject(identity.namespace)


def compact(previous, plan):
    previous = previous or {}
    history = list(previous.get("recent", []))
    counts = Counter(previous.get("summary", {}))
    history.append({"metric": plan["metric"], "group": plan["group"], "period": plan["period"],
                    "scope": plan["stores"], "weekend": plan["weekend"], "definition": plan["definition"]["version"]})
    while len(history) > 5 or (len(history) > 1 and len(canonical(history).encode("utf-8")) > CONTEXT_BUDGET - 300):
        dropped = history.pop(0)
        counts[dropped["metric"]] += 1
    context = {"recent": history, "summary": dict(counts), "turns": previous.get("turns", 0) + 1}
    return {**context, "context_bytes": len(canonical(context).encode("utf-8")), "token_budget": CONTEXT_BUDGET}

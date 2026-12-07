from contextlib import contextmanager
from datetime import UTC, date, datetime
import ast
import json
import re
import sqlite3
import time
import uuid

from .metrics import PRESET_UNITS, UNITS, formula_tree
from .settings import ACCOUNTANT, DATA, STORES, USERS, Denied, canonical, fingerprint, require_owner, scope, unseal

SCHEMA = """
CREATE TABLE IF NOT EXISTS definitions(metric TEXT, version INTEGER, effective TEXT, rule TEXT,
 label TEXT, description TEXT, PRIMARY KEY(metric,version));
CREATE TABLE IF NOT EXISTS reports(id TEXT PRIMARY KEY, subject TEXT, title TEXT, query_plan TEXT, answer TEXT,
 stale INTEGER DEFAULT 0, created TEXT);
CREATE TABLE IF NOT EXISTS schedules(id TEXT PRIMARY KEY, subject TEXT, report_id TEXT REFERENCES reports(id),
 trigger TEXT, active INTEGER DEFAULT 1, created TEXT);
CREATE TABLE IF NOT EXISTS notifications(id TEXT PRIMARY KEY, recipient TEXT, kind TEXT, payload TEXT, sent TEXT);
CREATE TABLE IF NOT EXISTS effects(subject TEXT, operation TEXT, key TEXT, hash TEXT, result TEXT,
 PRIMARY KEY(subject,operation,key));
CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, kind TEXT, event_day TEXT, stores TEXT, status TEXT DEFAULT 'pending',
 claimed_until REAL DEFAULT 0, lease TEXT, error TEXT, attempts INTEGER DEFAULT 0, UNIQUE(kind,event_day,stores));
CREATE TABLE IF NOT EXISTS runs(event_id TEXT, subject TEXT, schedule_id TEXT, result TEXT,
 PRIMARY KEY(event_id,subject,schedule_id));
CREATE TABLE IF NOT EXISTS threads(id TEXT PRIMARY KEY, subject TEXT, last_seen TEXT);
CREATE TABLE IF NOT EXISTS preferences(subject TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS episodes(id TEXT PRIMARY KEY, subject TEXT, question TEXT, plan TEXT, queries TEXT, created TEXT);
"""
RULES = {
    "sales": {
        "net": ("Net sales", "Sales after discounts and returns, excluding GST."),
        "tax-inclusive": ("Sales incl. GST", "Sales after discounts and returns, including GST."),
    },
    "margin": {
        "net": ("Gross margin", "Net sales less purchase cost, divided by net sales. Returns reverse revenue and cost."),
        "before-discount": ("Gross margin before discounts", "Sales before discounts and excluding GST, less purchase cost, divided by sales before discounts."),
    },
    "units": {"net": ("Net units sold", "Units sold less units returned. Voids contribute zero.")},
    "discounts": {"completed": ("Discount rate", "Discounts on completed sales divided by their value before discounts. Returns and voids are excluded.")},
    "bills": {"completed": ("Bill volume", "Completed sale and return bills. Voids are excluded.")},
    "returns": {"count": ("Returns", "Count of return bills.")},
    "basket": {
        "net": ("Average basket value", "Net sales excluding GST divided by completed sale and return bills."),
        "tax-inclusive": ("Average basket value incl. GST", "Net sales including GST divided by completed sale and return bills."),
    },
}


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


@contextmanager
def database(write=False):
    DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DATA / "workflow.sqlite", timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=15000")
    try:
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def initialize():
    with database() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
    with database(write=True) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(definitions)")}
        for column in ("formula", "unit"):
            if column not in columns:
                db.execute(f"ALTER TABLE definitions ADD COLUMN {column} TEXT")
        for metric, rules in RULES.items():
            if metric == "basket":
                continue
            rule, (label, description) = next(iter(rules.items()))
            db.execute("INSERT OR IGNORE INTO definitions(metric,version,effective,rule,label,description) "
                       "VALUES(?,1,'2025-12-01',?,?,?)",
                       (metric, rule, label, description))


def definitions(history=False):
    with database() as db:
        group = "" if history else "WHERE version=(SELECT MAX(version) FROM definitions AS latest WHERE latest.metric=d.metric)"
        return [dict(r) for r in db.execute(f"SELECT * FROM definitions AS d {group} ORDER BY metric, version DESC")]


def effect(identity, operation, key, args, action):
    if not re.fullmatch(r"[A-Za-z0-9:_-]{8,120}", key):
        raise Denied("Supply an idempotency key of 8–120 ASCII letters, digits, colons, underscores or hyphens.")
    digest = fingerprint(args)
    with database(write=True) as db:
        existing = db.execute("SELECT hash,result FROM effects WHERE subject=? AND operation=? AND key=?",
                              (identity.namespace, operation, key)).fetchone()
        if existing:
            if existing["hash"] != digest:
                raise Denied("This idempotency key is already bound to different input.")
            return json.loads(existing["result"])
        result = action(db)
        db.execute("INSERT INTO effects VALUES(?,?,?,?,?)",
                   (identity.namespace, operation, key, digest, canonical(result)))
        return result


def update_definition(identity, metric, rule, key, formula=None, label=None, unit=None):
    require_owner(identity)
    creating = metric == "custom"
    if creating:
        label = " ".join((label or "").split())
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9 -]{1,49}", label):
            raise Denied("Use a metric name of 2 to 50 letters, numbers, spaces or hyphens starting with a letter.")
        if label.lower() in RULES or any(label.lower() == name.lower() for rules in RULES.values() for name, _ in rules.values()):
            raise Denied("Choose a new metric name or edit the existing definition.")
        metric = "custom-" + re.sub(r"[- ]+", "-", label.lower()).strip("-")
    else:
        label = None
    if formula is not None:
        if metric not in RULES and not re.fullmatch(r"custom-[a-z][a-z0-9-]{0,49}", metric):
            raise Denied("Choose a metric from the glossary or publish a new one.")
        formula = ast.unparse(formula_tree(formula))
        if len(formula) > 180:
            raise Denied("Use a shorter formula.")
        unit = PRESET_UNITS.get(metric, unit)
        if unit is not None and unit not in UNITS:
            raise Denied("Choose a number, currency or percentage result.")
        rule = "formula"
    elif rule not in RULES.get(metric, {}):
        raise Denied("Choose a preset calculation or supply a formula.")

    def write(db):
        current = db.execute("SELECT * FROM definitions WHERE metric=? ORDER BY version DESC LIMIT 1", (metric,)).fetchone()
        if formula is None:
            name, description = RULES[metric][rule]
            format_name = None
        else:
            if creating and current:
                raise Denied("A metric with this name exists. Edit its formula to publish a new version.")
            if metric.startswith("custom-") and not current and not creating:
                raise Denied("Create the metric with a name before editing its formula.")
            name = current["label"] if current else (label if creating else next(iter(RULES[metric].values()))[0])
            format_name = unit or (current["unit"] if current else None) or "number"
            description = f"{formula} ({format_name})"
        if current and (current["rule"], current["formula"], current["unit"]) == (rule, formula, format_name):
            return dict(current)
        definition = {"metric": metric, "version": current["version"] + 1 if current else 1, "effective": now(),
                      "rule": rule, "label": name, "description": description, "formula": formula, "unit": format_name}
        db.execute("INSERT INTO definitions(metric,version,effective,rule,label,description,formula,unit) "
                   "VALUES(:metric,:version,:effective,:rule,:label,:description,:formula,:unit)", definition)
        db.execute("UPDATE reports SET stale=1 WHERE json_extract(query_plan,'$.metric')=? "
                   "AND json_extract(query_plan,'$.definition.version')<?", (metric, definition["version"]))
        return definition

    args = [metric, rule] if formula is None else [metric, rule, label, formula, unit]
    return effect(identity, "definition", key, args, write)


def report_for(db, identity, report_id):
    row = db.execute("SELECT * FROM reports WHERE id=? AND subject=?", (report_id, identity.namespace)).fetchone()
    if not row:
        raise Denied("Choose a saved report available to your account.")
    report = dict(row)
    scope(identity, json.loads(report["query_plan"])["stores"])
    report["plan"] = json.loads(report.pop("query_plan"))
    report["answer"] = json.loads(report["answer"])
    return report


def list_reports(identity):
    with database() as db:
        ids = db.execute("SELECT id FROM reports WHERE subject=? ORDER BY created DESC", (identity.namespace,)).fetchall()
        return [report_for(db, identity, row["id"]) for row in ids]


def save_report(identity, title, plan, answer, proof, key):
    check = unseal(proof, "report")
    if check.get("subject") != identity.namespace or check.get("hash") != fingerprint([plan, answer]):
        raise Denied("Save a verified answer from one of your copilot threads.")
    if not 1 <= len(title.strip()) <= 100:
        raise Denied("Use a report name between 1 and 100 characters.")
    scope(identity, plan["stores"])

    def write(db):
        active_version = db.execute("SELECT MAX(version) FROM definitions WHERE metric=?", (plan["metric"],)).fetchone()[0]
        stale = active_version != plan["definition"]["version"]
        report_id = uuid.uuid4().hex
        db.execute("INSERT INTO reports VALUES(?,?,?,?,?,?,?)",
                   (report_id, identity.namespace, title.strip(), canonical(plan), canonical(answer), stale, now()))
        return report_for(db, identity, report_id)

    return effect(identity, "save", key, [title, plan, answer], write)


def mark_stale(identity, report_id, key):
    require_owner(identity)

    def write(db):
        report = report_for(db, identity, report_id)
        metric = report["plan"]["metric"]
        version = db.execute("SELECT MAX(version) FROM definitions WHERE metric=?", (metric,)).fetchone()[0]
        if version <= report["plan"]["definition"]["version"]:
            raise Denied("This report already uses the current definition.")
        db.execute("UPDATE reports SET stale=1 WHERE id=?", (report_id,))
        return report_for(db, identity, report_id)

    return effect(identity, "mark-stale", key, report_id, write)


def schedule(identity, report_id, trigger, key):
    require_owner(identity)
    if trigger not in ("day_closed", "week_started"):
        raise Denied("Choose day_closed or week_started.")

    def write(db):
        report = report_for(db, identity, report_id)
        if report["stale"]:
            raise Denied("Run the report using the current definition before scheduling it.")
        found = db.execute("SELECT * FROM schedules WHERE report_id=? AND trigger=? AND active=1",
                           (report_id, trigger)).fetchone()
        if found:
            return dict(found)
        schedule_id = uuid.uuid4().hex
        db.execute("INSERT INTO schedules VALUES(?,?,?,?,1,?)",
                   (schedule_id, identity.namespace, report_id, trigger, now()))
        return dict(db.execute("SELECT * FROM schedules WHERE id=?", (schedule_id,)).fetchone())

    return effect(identity, "schedule", key, [report_id, trigger], write)


def cancel(identity, schedule_id, key):
    require_owner(identity)

    def write(db):
        change = db.execute("UPDATE schedules SET active=0 WHERE id=? AND subject=?", (schedule_id, identity.namespace))
        if not change.rowcount:
            raise Denied("Choose a schedule owned by your account.")
        return {"id": schedule_id, "active": False}

    return effect(identity, "cancel", key, schedule_id, write)


def schedules(identity):
    with database() as db:
        return [dict(row) for row in db.execute(
            "SELECT s.*, r.title, r.stale FROM schedules s JOIN reports r ON r.id=s.report_id "
            "WHERE s.subject=? ORDER BY s.created DESC", (identity.namespace,))]


def mock_send(identity, recipient, kind, key, approval, report_id=None, payload=None):
    if kind == "external_report":
        require_owner(identity)
        if recipient != ACCOUNTANT:
            raise Denied("The recipient is outside the approved recipient list.")
        with database() as db:
            report = report_for(db, identity, report_id)
        claim = unseal(approval, "external-approval")
        if any(claim.get(name) != value for name, value in {
            "subject": identity.namespace, "recipient": recipient, "report_id": report_id,
            "hash": fingerprint(report["answer"]), "key": key,
        }.items()):
            raise Denied("Owner approval must match this report snapshot, recipient and delivery.")
        answer = report["answer"]
        payload = {name: answer[name] for name in ("period", "scope", "definition", "table", "tie_out", "queries")}
        payload["customer_data"] = "Excluded from the verified aggregate report"
    elif kind in ("daily_note", "weekly_digest"):
        user = USERS.get(recipient)
        if user != identity:
            raise Denied("Internal notes can only be sent to the authenticated recipient.")
        claim = unseal(approval, "event-delivery")
        if claim.get("subject") != identity.namespace or claim.get("key") != key or claim.get("hash") != fingerprint(payload):
            raise Denied("A signed event delivery is required.")
        scope(identity, payload["stores"])
    else:
        raise Denied("Choose daily_note, weekly_digest or external_report.")

    def write(db):
        delivery_id = uuid.uuid4().hex
        db.execute("INSERT INTO notifications VALUES(?,?,?,?,?)",
                   (delivery_id, recipient, kind, canonical(payload), now()))
        return {"id": delivery_id, "recipient": recipient, "kind": kind, "status": "mock-delivered"}

    return effect(identity, f"notify:{kind}", key, [recipient, report_id, payload], write)


def inbox(identity):
    with database() as db:
        rows = db.execute("SELECT * FROM notifications WHERE recipient=? OR "
                          "(?='owner' AND kind='external_report') ORDER BY sent DESC",
                          (identity.user_id, identity.role))
        return [{**dict(row), "payload": json.loads(row["payload"])} for row in rows]


def enqueue(kind, event_day, stores, event_id):
    event_day = date.fromisoformat(event_day).isoformat()
    if kind not in ("day_closed", "week_started") or not set(stores).issubset(STORES) or not stores:
        raise Denied("Use day_closed or week_started and a nonempty list of sandbox stores.")
    if not re.fullmatch(r"[A-Za-z0-9:_-]{4,100}", event_id):
        raise Denied("Use a stable event ID with 4–100 letters, digits, colons, underscores or hyphens.")
    if kind == "week_started" and date.fromisoformat(event_day).weekday() != 0:
        raise Denied("A week_started event must be dated on a Monday.")
    selected = canonical(sorted(set(stores)))
    with database(write=True) as db:
        found = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        if found and (found["kind"], found["event_day"], found["stores"]) != (kind, event_day, selected):
            raise Denied("An event ID cannot be reused for a different event.")
        insert = db.execute("INSERT OR IGNORE INTO events(id,kind,event_day,stores) VALUES(?,?,?,?)",
                            (event_id, kind, event_day, selected))
        row = db.execute("SELECT * FROM events WHERE kind=? AND event_day=? AND stores=?",
                         (kind, event_day, selected)).fetchone()
        return {**dict(row), "duplicate": not bool(insert.rowcount)}


def claim_event():
    with database(write=True) as db:
        event = db.execute("SELECT * FROM events WHERE status IN ('pending','running') AND claimed_until<? "
                           "ORDER BY rowid LIMIT 1", (time.time(),)).fetchone()
        if not event:
            return None
        lease = uuid.uuid4().hex
        db.execute("UPDATE events SET status='running', claimed_until=?, lease=?, attempts=attempts+1 WHERE id=?",
                   (time.time() + 120, lease, event["id"]))
        return {**dict(event), "lease": lease, "stores": json.loads(event["stores"])}


def finish_event(event, error=None):
    with database(write=True) as db:
        db.execute("UPDATE events SET status=?, error=?, claimed_until=? WHERE id=? AND lease=?",
                   ("pending" if error else "done", error, time.time() + min(60, 2 + 2 ** min(event["attempts"], 5)) if error else 0,
                    event["id"], event["lease"]))


def save_run(event_id, identity, schedule_id, result):
    with database(write=True) as db:
        db.execute("INSERT OR IGNORE INTO runs VALUES(?,?,?,?)",
                   (event_id, identity.namespace, schedule_id, canonical(result)))


def run_results(identity):
    with database() as db:
        return [{**dict(row), "result": json.loads(row["result"])} for row in db.execute(
            "SELECT * FROM runs WHERE subject=? ORDER BY rowid DESC", (identity.namespace,))]

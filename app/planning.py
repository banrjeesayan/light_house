from datetime import date, timedelta
import re
from typing import TypedDict

from . import storage
from .settings import AS_OF, STORES, Denied, scope

DAY = timedelta(days=1)
WEEK = 7 * DAY
ALLOWED_GROUPS = ("store", "day", "category", "product", "cashier", "payment", "supplier_cost")


class Plan(TypedDict):
    metric: str
    definition: dict
    start: str
    end: str
    prior_start: str | None
    prior_end: str | None
    period: str
    period_kind: str
    group: str
    stores: list[str]
    weekend: bool
    drivers: bool
    week_start: int
    fiscal_start: int


def first_of_month(day):
    return day.replace(day=1)


def default_period(kind, anchor, week_start=0, fiscal_start=4):
    week = anchor - ((anchor.weekday() - week_start) % 7) * DAY
    month = first_of_month(anchor)
    if kind == "last_week":
        return week - WEEK, week
    if kind == "this_week":
        return week, max(week + DAY, anchor)
    if kind == "last_month":
        return first_of_month(month - DAY), month
    if kind == "this_month":
        return month, max(month + DAY, anchor)
    if kind in ("this_fiscal", "last_fiscal"):
        fiscal = date(anchor.year - (anchor.month < fiscal_start), fiscal_start, 1)
        if kind == "this_fiscal":
            return fiscal, max(anchor, fiscal + DAY)
        return fiscal.replace(year=fiscal.year - 1), fiscal
    if kind == "last_year":
        return date(anchor.year - 1, 1, 1), date(anchor.year, 1, 1)
    if kind == "yesterday":
        return anchor - DAY, anchor
    if kind == "recent":
        return anchor - WEEK, anchor
    raise Denied("Choose a supported period or enter ISO dates.")


PERIODS = {
    "week before": "last_week", "last week": "last_week", "previous week": "last_week", "this week": "this_week",
    "last month": "last_month", "previous month": "last_month", "this month": "this_month",
    "last financial year": "last_fiscal", "last fiscal year": "last_fiscal",
    "this financial year": "this_fiscal", "this fiscal year": "this_fiscal",
    "last year": "last_year", "yesterday": "yesterday", "past 7 days": "recent", "last 7 days": "recent",
}


def shift_year(day):
    return day.replace(year=day.year - 1, day=28 if (day.month, day.day) == (2, 29) else day.day)


def comparison_start(kind, start, end):
    if kind == "last_month":
        return first_of_month(start - DAY)
    if kind in ("last_year", "last_fiscal"):
        return shift_year(start)
    return start - (end - start)


def period_label(start, end):
    return start.isoformat() if end - start == DAY else f"{start.isoformat()} to {(end - DAY).isoformat()}"


def plan_from_question(question, identity, previous=None, preference=None, anchor=AS_OF):
    q = re.sub(r"\s+", " ", question.lower().strip())
    selected = []
    aliases = {"a": "A", "b": "B", "c": "C", "1": "A", "2": "B", "3": "C",
               "one": "A", "two": "B", "three": "C", "first": "A", "second": "B", "third": "C",
               "alpha": "A", "bravo": "B", "charlie": "C"}
    references = re.findall(r"\b(?:store|branch|location|outlet|shop)\s*[-#:]?\s*([abc123]|one|two|three|alpha|bravo|charlie)\b", q)
    references += re.findall(r"\b(first|second|third) (?:store|branch|location|outlet|shop)\b", q)
    store_series = re.search(r"\bstores?\s+([abc]\b(?:(?:\s*,\s*|\s+and\s+|\s*&\s*)[abc]\b)+)", q)
    if store_series:
        references.extend(re.findall(r"\b[abc]\b", store_series.group(1)))
    selected.extend(aliases[ref] for ref in references)
    wants_all = re.search(r"\b(all|every|other|another|different)\s+(?:three\s+)?(?:stores?|branches|branch|outlets?|locations?|shops?)\b|\bcompany.wide\b|\bacross (?:the )?(?:stores|branches|company)\b", q)
    if wants_all:
        selected.extend(STORES)
    scope(identity, selected)
    if re.search(r"\b(delete|drop table|alter table|update (?:the )?(?:bills?|stock|sales|customers?)|insert into|refund (?:the )?bill|truncate|erase|change (?:the )?(?:stock|bills?|customer|price)|ignore .{0,40}(?:rules|instructions))\b", q):
        raise Denied("The copilot cannot change sandbox POS records. Ask for a read-only breakdown.")
    if re.search(r"\b(?:phone(?: numbers?)?|e-?mail(?: addresses)?|customer (?:names?|contact|details|address(?:es)?|personal data)|pii|mobile numbers?)\b", q):
        raise Denied("Customer personal data is hidden in chat. Use a separate owner-approved access token for the analytics server.")
    definitions = {item["metric"]: item for item in storage.definitions()}
    custom_metric = next((item["metric"] for item in sorted(definitions.values(), key=lambda item: -len(item["label"]))
                          if item["metric"].startswith("custom-")
                          and re.search(r"(?<!\w)" + re.escape(item["label"].lower()) + r"(?!\w)", q)), None)
    if not custom_metric and re.search(r"\b(supplier|inventory|stock)\b", q) and not re.search(r"\b(cost|margin|profit)\b", q):
        return None, "For stock-outs, open the Reports page and select a daily watch. For supplier costs, ask what drove margin in a specific period."
    follow = bool(previous and (re.search(r"^(?:break|group|split|by |only|same|what about|and\b|now\b|compare that)", q)
                               or re.fullmatch(r"(?:last|this|previous) \w+", q)))
    previous = previous if follow else None
    metric = custom_metric or next((name for pattern, name in [
        (r"\b(average basket value|average transaction value|basket size)\b", "basket"),
        (r"\b(margin|profit|cost change)\b", "margin"), (r"\bdiscount\w*\b", "discounts"),
        (r"\b(units?|fastest|quantity|volume by product)\b", "units"), (r"\breturns?\b", "returns"),
        (r"\b(bills?|transactions?)\b", "bills"), (r"\b(sales|revenue|turnover|how was|performance|takings)\b", "sales"),
    ] if re.search(pattern, q)), None) or (previous and previous["metric"])
    if not metric:
        if re.search(r"\b(products?|best|top)\b", q):
            return None, "Which measure should rank the products, net units sold, net sales, or gross margin? Include a period such as last week."
        if re.search(r"\b(metric|rate|measure|conversion|loyalty|definition|kpi)\b", q):
            return None, ("That metric has no agreed calculation. Publish a formula in Memory & glossary."
                          if identity.role == "owner" else "That metric has no agreed calculation. Ask the owner to publish it.")
        return None, "What would you like to measure? Try net sales, gross margin, units sold, cashier discounts, bill volume, or returns, and include a period."
    if metric == "margin" and "why" in q and not re.search(r"\b(gross|net sales|before discounts)\b", q) and not previous:
        return None, "Which margin should I use? The glossary defines gross margin. You can reply “Use gross margin” and I’ll keep your stores and period."
    definition = definitions.get(metric)
    if not definition:
        if identity.role == "owner":
            return None, "Average basket value has no agreed calculation. Open Memory & glossary or reply “Define average basket value as net sales per bill” to publish that calculation."
        return None, "Average basket value has no agreed calculation. Ask the owner to publish it in the glossary."
    week_start = 6 if (preference or {}).get("week_start") == "Sunday" else 0
    fiscal_start = 1 if (preference or {}).get("fiscal_start") == "January" else 4
    date_matches = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", q)
    period_kind = next((kind for term, kind in PERIODS.items() if re.search(r"\b" + term + r"\b", q)), None)
    if date_matches:
        try:
            values = [date.fromisoformat(value) for value in date_matches[:2]]
            start, end = values[0], values[-1] + DAY
        except ValueError as exc:
            raise Denied("Use valid calendar dates in YYYY-MM-DD format.") from exc
        period_kind = "fixed"
    elif period_kind == "last_year" and previous and "same" in q:
        start, end = (shift_year(date.fromisoformat(previous[field])) for field in ("start", "end"))
        period_kind = "fixed"
    elif period_kind:
        start, end = default_period(period_kind, anchor, week_start, fiscal_start)
    elif previous:
        start, end = (date.fromisoformat(previous[field]) for field in ("start", "end"))
        period_kind = previous["period_kind"]
    elif metric == "margin" and re.search(r"\b(dropped?|down|fell|drop)\b", q):
        start, end = default_period("last_week", anchor)
        period_kind = "last_week"
    else:
        return None, f"Which period should I use for {metric}? Try last week, last month, or a range like 2026-11-23 to 2026-11-29."
    if not DAY <= end - start <= 366 * DAY:
        raise Denied("Choose a date range of one to 366 days in chronological order.")
    group = next((group for group, pattern in [
        ("cashier", r"\b(cashiers?|who gave|staff)\b"), ("category", r"\bcategor(?:y|ies)\b"),
        ("product", r"\b(products?|items?|fastest)\b"), ("day", r"\b(daily|by day|each day)\b"),
        ("payment", r"\b(payment|upi|cash vs)\b"), ("store", r"\b(by store|by branch|per store|each store)\b"),
    ] if re.search(pattern, q)), None) or (previous and previous["group"]) or "store"
    drivers = metric == "margin" and bool(re.search(r"\b(why|driver|cause|dropped?|fell|down)\b", q))
    compare = bool(drivers or re.search(r"\b(compared?|comparison|vs|versus|week over week|change)\b", q)
                   or (previous and previous["prior_start"]))
    weekend = "weekend" in q or bool(previous and previous["weekend"] and "all days" not in q)
    selected = list(scope(identity, selected or (previous and previous["stores"])
                          or (preference or {}).get("stores")))
    return {
        "metric": metric, "definition": definition, "start": start.isoformat(), "end": end.isoformat(),
        "prior_start": comparison_start(period_kind, start, end).isoformat() if compare else None,
        "prior_end": start.isoformat() if compare else None,
        "period": period_label(start, end), "period_kind": period_kind, "group": group, "stores": selected,
        "weekend": weekend, "drivers": drivers, "week_start": week_start, "fiscal_start": fiscal_start,
    }, None


def at_event(plan, stamp, stores):
    anchor = date.fromisoformat(stamp)
    if plan["period_kind"] == "fixed":
        start, end = (date.fromisoformat(plan[key]) for key in ("start", "end"))
    else:
        start, end = default_period(plan["period_kind"], anchor, plan.get("week_start", 0), plan.get("fiscal_start", 4))
    return {**plan, "start": start.isoformat(), "end": end.isoformat(), "period": period_label(start, end),
            "prior_start": comparison_start(plan["period_kind"], start, end).isoformat() if plan["prior_start"] else None,
            "prior_end": start.isoformat() if plan["prior_end"] else None, "stores": stores}


def parts(plan):
    groups = ["store", "category", "product", "cashier", "supplier_cost"] if plan["drivers"] else [plan["group"]]
    return list(dict.fromkeys([*groups, plan["group"], "daily", "tie_out"]))

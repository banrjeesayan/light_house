from dataclasses import dataclass

from .metrics import COMPONENTS, metric_sql
from .settings import Denied

GROUPS = {
    "store": "s.store",
    "day": "s.day",
    "daily": "s.day",
    "category": "s.category",
    "product": "s.product",
    "cashier": "s.store || ' · ' || coalesce(t.name, s.cashier)",
    "payment": "s.payment",
}


@dataclass(frozen=True)
class Query:
    sql: str
    parameters: tuple


def ranges(plan):
    values = [("current", plan["start"], plan["end"])]
    if plan["prior_start"]:
        values.append(("previous", plan["prior_start"], plan["prior_end"]))
    placeholders = ", ".join("(?, ?, ?)" for _ in values)
    return f"WITH periods(period, start, until) AS (VALUES {placeholders})", tuple(v for row in values for v in row)


def date_group(plan, group):
    from datetime import date

    if group in ("daily", "day") and (date.fromisoformat(plan["end"]) - date.fromisoformat(plan["start"])).days > 95:
        return "date(s.day, 'weekday 0', '-6 days')"
    return GROUPS[group]


def write_query(plan, group):
    cte, args = ranges(plan)
    weekend = " AND strftime('%w', s.day) IN ('0','6')" if plan["weekend"] else ""
    if group == "supplier_cost":
        sql = f"""{cte}
SELECT p.period, s.category AS label, ROUND(AVG(s.unit_cost_paise)/100.0,2) AS value
FROM periods p JOIN supplier_costs s
  ON s.effective_day=(SELECT MAX(c.effective_day) FROM supplier_costs c
                     WHERE c.store=s.store AND c.product=s.product AND c.effective_day<p.until)
GROUP BY p.period, s.category ORDER BY p.period, label"""
    elif group == "tie_out":
        measures = ",\n       ".join(
            f"CASE WHEN COUNT(s.{column})=COUNT(s.day) THEN SUM(s.{column}) END AS {key}"
            for key, (column, _, _) in COMPONENTS.items()
        )
        sql = f"""{cte}
SELECT p.period, s.store AS label, COUNT(s.day) AS days, {measures},
       SUM(s.expected_shifts-s.loaded_shifts) AS missing_shifts
FROM periods p JOIN close_totals s ON s.day>=p.start AND s.day<p.until{weekend}
GROUP BY p.period, s.store ORDER BY p.period, label"""
    else:
        expression = date_group(plan, group)
        measure = metric_sql(plan["definition"])
        components = ",\n       ".join(
            f"{aggregate} AS {key}" for key, (_, aggregate, _) in COMPONENTS.items()
        )
        extra = " LEFT JOIN staff t ON t.store=s.store AND t.cashier=s.cashier" if group == "cashier" else ""
        sql = f"""{cte}
SELECT p.period, {expression} AS label, ROUND({measure},2) AS value,
       {components}
FROM periods p JOIN sales s ON s.day>=p.start AND s.day<p.until{extra}{weekend}
GROUP BY p.period, {expression}
ORDER BY p.period, {"label" if group in ("daily", "day") else "value DESC, label"}"""
    return Query(sql, args)


def verify_query(plan, group, proposed):
    """Independently verify this plan's permitted query shape, comparisons, scope and join."""
    if not isinstance(proposed, Query) or group not in (*GROUPS, "supplier_cost", "tie_out"):
        raise Denied("The query verifier rejected an unknown query part.")
    statement = proposed.sql
    if ";" in statement or "--" in statement or "/*" in statement or not statement.startswith("WITH periods("):
        raise Denied("The query verifier requires one parameterized read statement.")
    dates = ("current", plan["start"], plan["end"])
    if plan["prior_start"]:
        dates += ("previous", plan["prior_start"], plan["prior_end"])
    if proposed.parameters != dates:
        raise Denied("The query verifier found a date range outside the approved plan.")
    approved = write_query(plan, group)
    if " ".join(statement.split()) != " ".join(approved.sql.split()):
        raise Denied("The query verifier found a mismatch in the metric, join, grouping or date filters.")
    return approved

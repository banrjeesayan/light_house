import ast
import math
import operator

from .settings import Denied


# Each component is recorded in the close ledger and independently computed from POS lines.
COMPONENTS = {
    "net": ("net_paise", "SUM(s.net_paise)", "net_sales"),
    "cost": ("cost_paise", "SUM(s.cost_paise)", "purchase_cost"),
    "tax": ("tax_paise", "SUM(s.tax_paise)", "gst"),
    "gross": ("gross_paise", "SUM(s.gross_paise)", "gross_sales"),
    "units": ("units", "SUM(s.units)", "units"),
    "discounts": ("discount_paise", "SUM(CASE WHEN s.status='sale' THEN s.discount_paise ELSE 0 END)", "discount_amount"),
    "discount_base": ("discount_base_paise", "SUM(CASE WHEN s.status='sale' THEN s.gross_paise ELSE 0 END)", "discount_base"),
    "bills": ("bills", "COUNT(DISTINCT CASE WHEN s.status IN ('sale','return') THEN s.bill END)", "bill_count"),
    "returns": ("returns", "COUNT(DISTINCT CASE WHEN s.status='return' THEN s.bill END)", "returns"),
}
INPUTS = {name: (key, column.endswith("_paise")) for key, (column, _, name) in COMPONENTS.items()}
PRESET_FORMULAS = {
    "sales": {"net": "net_sales", "tax-inclusive": "net_sales + gst"},
    "margin": {"net": "100 * (net_sales - purchase_cost) / net_sales",
               "before-discount": "100 * (gross_sales - purchase_cost) / gross_sales"},
    "units": {"net": "units"},
    "discounts": {"completed": "100 * discount_amount / discount_base"},
    "bills": {"completed": "bill_count"},
    "returns": {"count": "returns"},
    "basket": {"net": "net_sales / bill_count", "tax-inclusive": "(net_sales + gst) / bill_count"},
}
PRESET_UNITS = {"sales": "currency", "basket": "currency", "margin": "percent", "discounts": "percent",
                "bills": "number", "returns": "number", "units": "number"}
UNITS = ("number", "currency", "percent")
OPERATORS = {ast.Add: ("+", operator.add), ast.Sub: ("-", operator.sub),
             ast.Mult: ("*", operator.mul), ast.Div: ("/", operator.truediv)}


def formula_tree(formula):
    error = "Use up to 180 characters with approved metric inputs, numbers, +, -, *, / and parentheses."
    if len(formula) > 180:
        raise Denied(error)
    try:
        tree = ast.parse(formula.strip(), mode="eval").body
    except (SyntaxError, ValueError) as exc:
        raise Denied(error) from exc
    if sum(1 for _ in ast.walk(tree)) > 40:
        raise Denied(error)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in INPUTS:
            continue
        if isinstance(node, ast.Constant) and type(node.value) in (int, float) and abs(node.value) <= 1_000_000:
            continue
        if isinstance(node, (ast.BinOp, ast.Load, ast.UnaryOp, ast.UAdd, ast.USub)) or type(node) in OPERATORS:
            continue
        raise Denied(error)
    if not any(isinstance(node, ast.Name) for node in ast.walk(tree)):
        raise Denied("A metric formula must use at least one approved input.")
    return tree


def formula_for(definition):
    return definition.get("formula") or PRESET_FORMULAS[definition["metric"]][definition["rule"]]


def unit_for(definition):
    return definition.get("unit") or PRESET_UNITS[definition["metric"]]


def metric_sql(definition):
    def render(node):
        if isinstance(node, ast.Name):
            key, is_money = INPUTS[node.id]
            aggregate = COMPONENTS[key][1]
            return f"({aggregate}/100.0)" if is_money else aggregate
        if isinstance(node, ast.Constant):
            return str(node.value)
        if isinstance(node, ast.UnaryOp):
            sign = "-" if isinstance(node.op, ast.USub) else "+"
            return f"({sign}{render(node.operand)})"
        left, right = render(node.left), render(node.right)
        symbol = OPERATORS[type(node.op)][0]
        if isinstance(node.op, ast.Div):
            return f"({left}*1.0/NULLIF({right},0))"
        return f"({left}{symbol}{right})"

    return render(formula_tree(formula_for(definition)))


def metric_value(definition, components):
    def evaluate(node):
        if isinstance(node, ast.Name):
            key, is_money = INPUTS[node.id]
            value = components[key]
            return value / 100 if is_money else value
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.UnaryOp):
            value = evaluate(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        operation = OPERATORS[type(node.op)][1]
        return operation(evaluate(node.left), evaluate(node.right))

    try:
        value = evaluate(formula_tree(formula_for(definition)))
        return round(value, 2) if math.isfinite(value) else None
    except (TypeError, ZeroDivisionError, OverflowError):
        return None


def component_totals(rows, *, complete=False):
    return {key: None if complete and (not rows or any(row.get(key) is None for row in rows))
            else sum(row.get(key) or 0 for row in rows) for key in COMPONENTS}

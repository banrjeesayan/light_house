from contextlib import closing
import sqlite3
import time

from .metrics import COMPONENTS
from .seed import seed
from .settings import DATA, Denied, authenticate, scope

TABLES = {
    "sales": ("fact_lines", "day hour bill product category cashier units gross_paise discount_paise net_paise tax_paise cost_paise status payment"),
    "close_totals": ("ledger_close", "day expected_shifts loaded_shifts " +
                     " ".join(column for column, _, _ in COMPONENTS.values())),
    "inventory": ("stock_snapshots", "day product on_hand"),
    "supplier_costs": ("supplier_prices", "effective_day product category supplier unit_cost_paise"),
    "staff": ("staff_directory", "cashier name"),
}
CUSTOMERS = ("client_directory", "customer_id name phone email")
FUNCTIONS = frozenset("abs avg coalesce count date ifnull lower max min nullif printf round strftime sum total upper".split())
ROW_LIMIT = 200
QUERY_TIMEOUT = 1.5


def catalog(personal=False):
    return {name: ["store", *columns.split()]
            for name, (_, columns) in (TABLES | ({"customers": CUSTOMERS} if personal else {})).items()}


def query(identity, sql, params=(), stores=(), access_token=None):
    selected = scope(identity, stores)
    allowed = TABLES.copy()
    if access_token:
        if identity.role != "owner" or authenticate(access_token, "personal-data") != identity:
            raise Denied("Customer columns require an owner-approved access token.")
        allowed["customers"] = CUSTOMERS
    if not isinstance(sql, str) or len(sql) > 12000 or not sql.lstrip().lower().startswith(("select", "with")):
        raise Denied("Only one read-only SELECT query is allowed.")
    if len(params) > 100 or any(
        not isinstance(p, (str, int, float, type(None))) or isinstance(p, str) and len(p) > 512
        for p in params
    ):
        raise Denied("Use at most 100 scalar query parameters.")
    path = DATA / "sandbox.sqlite"
    seed(path)
    uri = path.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        store_literals = ",".join(f"'{store}'" for store in selected)
        for public, (private, columns) in allowed.items():
            selected_columns = ", ".join(["store", *columns.split()])
            db.execute(f"CREATE TEMP VIEW {public} AS SELECT {selected_columns} FROM main.{private} "
                       f"WHERE store IN ({store_literals})")
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")

        def authorize(action, arg1, arg2, database, origin):
            if action == sqlite3.SQLITE_READ:
                if database == "temp" and arg1 in allowed:
                    return sqlite3.SQLITE_OK
                view = allowed.get(origin)
                if database == "main" and view and view[0] == arg1 and arg2 in ("", "store", *view[1].split()):
                    return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_SELECT:
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_FUNCTION and arg2 in FUNCTIONS:
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        db.set_authorizer(authorize)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 64_000)
        deadline = time.monotonic() + QUERY_TIMEOUT
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        try:
            cursor = db.execute(sql, params)
            keys = [col[0] for col in cursor.description]
            if len(keys) != len(set(keys)):
                raise Denied("Give each result column a unique name.")
            rows = [dict(row) for row in cursor.fetchmany(ROW_LIMIT + 1)]
        except sqlite3.Error as error:
            message = str(error)
            if message == "interrupted":
                raise Denied("Query timed out. Narrow the date range or simplify the grouping.") from None
            if any(word in message for word in ("authorized", "prohibited", "no such table", "no such column", "one statement")):
                raise Denied("Use one SELECT over the listed scoped tables and their exposed columns.") from None
            raise Denied(f"The read-only query could not run: {message[:200]}") from None
    return {"sql": sql, "params": list(params), "stores": list(selected), "rows": rows[:ROW_LIMIT],
            "columns": keys, "truncated": len(rows) > ROW_LIMIT, "row_limit": ROW_LIMIT}

"""The CFO view for one tenant and month: the payload behind /cfo (ADR 0033).

Puts together the arithmetic (src/spend_report.py), Aito's `_relate` lift
(src/unusual_this_month.py) and the line checks (src/cfo_lines.py). Each
step's `kind` tells the page what sort of answer it is showing, so a sum is
never dressed as a prediction.
"""

from collections import Counter

from src.account_groups import account_group_of
from src.anomaly_service import scan_invoice
from src.assistant_modes import GL_AUTOFILL, assistant_mode, assistant_summary
from src.invoice_service import REVIEW_THRESHOLD
from src.cfo_lines import (
    apply_overrides,
    at_stake,
    check_lines,
    likely_duplicates,
    lines_behind,
    overridden_invoice_ids,
)
from src.spend_report import (
    CAPEX_ACCOUNT,
    forecast_range,
    month_comparison,
    month_of,
    monthly_spend,
    spend_drivers,
)
from src.unusual_this_month import unusual_this_month

# The fields a change is split by: account, vendor and cost centre.
DRIVER_FIELDS = ("account_group", "gl_code", "vendor", "cost_centre")
# Derived here, not stored in Aito, so `_relate` cannot be asked about it.
# Follow-up (not built): store it as a column and relate at group level too.
NOT_AN_AITO_COLUMN = {"account_group": "by account: see the Account tab"}
TOP_DRIVERS = 8
# More than the largest tenant holds (16,000 in the fixture).
MAX_TENANT_INVOICES = 50000
# The share of a month's invoices that must be coded for the page to open on it.
CODED_SHARE = 0.9

KINDS = {"spend": "sum", "forecast": "arithmetic", "drivers": "sum",
         "unusual": "aito_relate", "lines": "aito_predict"}


def tenant_invoices(client, customer_id: str) -> list[dict]:
    """Every invoice of the tenant, with the fields the report reads.

    Raises when the answer is cut short: a sum over part of a month is a
    wrong number, not an approximate one.
    """
    result = client.search("invoices", {"customer_id": customer_id}, limit=MAX_TENANT_INVOICES)
    hits = result.get("hits", [])
    if "total" not in result:
        raise RuntimeError(f"invoices for {customer_id}: the answer has no total, "
                           "so a cut-short list cannot be told from a complete one")
    total = result["total"]
    if total > len(hits):
        raise RuntimeError(f"invoices for {customer_id}: {total} exist, "
                           f"{len(hits)} returned at limit={MAX_TENANT_INVOICES}")
    return hits


def booked(invoices: list[dict]) -> list[dict]:
    """Invoices coded to an account. One still waiting for coding is not yet
    in the books, so it is not spend; the report counts it separately.

    Each operating invoice gets its account group; capex keeps none (it is
    not spend, and the spend sums leave it out)."""
    return [{**inv, "account_group": account_group_of(inv["gl_code"])} if inv["gl_code"] != CAPEX_ACCOUNT
            else inv for inv in invoices if inv.get("routed", True)]


# Why the lift column can be empty on the v1 API: there, `$on` with the
# two-condition scope returned counts that do not describe the month (the
# month's size changed from one hit to the next; probe run 51042679462).
LIFT_NEEDS_V2 = "needs the Aito v2 API"


def build_report(client, customer_id: str, month: str | None = None,
                 invoices: list[dict] | None = None, with_lift: bool = True) -> dict:
    """Steps 1-3 for `month` (default: the tenant's latest month).

    `with_lift=False` leaves out the `_relate` column, for a client on the
    v1 API; the euros are the same either way.
    """
    everything = tenant_invoices(client, customer_id) if invoices is None else invoices
    invoices = booked(everything)
    months = monthly_spend(invoices)
    available = list(months)
    if not available:
        return {"customer_id": customer_id, "month": None, "months_available": [], "kinds": KINDS}
    basis = None
    if month is None:
        month, basis = default_month(everything, available)
    if month not in months:
        raise ValueError(f"{customer_id} has no invoices in {month}; "
                         f"months with invoices run {available[0]}..{available[-1]}")

    comparison = month_comparison(months, month)
    drivers = {}
    for field in DRIVER_FIELDS:
        if with_lift and field not in NOT_AN_AITO_COLUMN:
            unusual = unusual_this_month(client, customer_id, month, field, comparison["invoices"])
        else:
            unusual = {"lifts": {}, "too_few_invoices": False, "min_invoices": None}
        rows = shown_drivers(spend_drivers(invoices, month, field))
        for row in rows:
            row["unusual"] = unusual["lifts"].get(row["key"])
        drivers[field] = {"rows": rows, "too_few_invoices": unusual["too_few_invoices"],
                          "min_invoices": unusual["min_invoices"],
                          "lift_unavailable": NOT_AN_AITO_COLUMN.get(field)
                          or (None if with_lift else LIFT_NEEDS_V2)}

    month_lines = [inv for inv in invoices if month_of(inv) == month]
    pending = [inv for inv in everything if not inv.get("routed", True) and month_of(inv) == month]
    duplicates = likely_duplicates(month_lines)
    return {
        "customer_id": customer_id,
        "month": month,
        # Why this month was opened when none was asked for; None when one was.
        "default_month_basis": basis,
        "months_available": available,
        "kinds": KINDS,
        "spend": comparison,
        "history": [{"month": m, **totals} for m, totals in months.items() if m <= month],
        "forecast": forecast_range({m: t for m, t in months.items() if m <= month}, month),
        "drivers": drivers,
        "duplicates": duplicates,
        "duplicates_at_stake": round(sum(d["extra"] for d in duplicates), 2),
        "pending": {"invoices": len(pending),
                    "amount": round(sum(float(inv["amount"]) for inv in pending), 2)},
    }


def default_month(everything: list[dict], available: list[str]) -> tuple[str, str]:
    """The month the page opens on, and why: the latest month with at least
    CODED_SHARE of its invoices coded (Antti, 23.12.2026).

    A month still waiting for coding has partial spend, so opening on it
    would lead with a wrong number. Any month can still be picked.
    """
    coded, waiting = Counter(), Counter()
    for inv in everything:
        (coded if inv.get("routed", True) else waiting)[month_of(inv)] += 1
    bar = f"{CODED_SHARE:.0%}"
    for month in reversed(available):
        if coded[month] / (coded[month] + waiting[month]) >= CODED_SHARE:
            return month, f"the latest month with at least {bar} of its invoices coded"
    return available[-1], f"the latest month: no month has {bar} of its invoices coded"


def shown_drivers(drivers: list[dict]) -> list[dict]:
    """The largest drivers, and one "all others" row carrying the rest, so the
    rows on the page add up exactly to the month's change."""
    shown, rest = drivers[:TOP_DRIVERS], drivers[TOP_DRIVERS:]
    if not rest:
        return shown

    def total(column: str) -> float:
        return sum(round(d[column] * 100) for d in rest) / 100

    return shown + [{"key": None, "others": len(rest), "this_month": total("this_month"),
                     "previous_month": total("previous_month"), "change": total("change")}]


def driver_lines(client, customer_id: str, month: str, field: str, key: str,
                 invoices: list[dict] | None = None) -> dict:
    """Step 4-5 for one driver: its lines, each checked, and the euros at stake.

    The scan is the expensive part and may be cached by the caller as
    `scan_driver_lines`; the override join is `with_overrides`, every time.
    """
    return with_overrides(scan_driver_lines(client, customer_id, month, field, key, invoices),
                          overridden_invoice_ids(client, customer_id))


def scan_driver_lines(client, customer_id: str, month: str, field: str, key: str,
                      invoices: list[dict] | None = None) -> dict:
    """The driver's lines with their flags, before any override is applied."""
    if field not in DRIVER_FIELDS:
        raise ValueError(f"not a driver field: {field!r}; expected one of {DRIVER_FIELDS}")
    invoices = booked(tenant_invoices(client, customer_id) if invoices is None else invoices)
    lines = lines_behind(invoices, month, field, key)

    def scan(inv: dict) -> dict | None:
        flag = scan_invoice(client, inv)
        return flag.to_dict(with_why=True) if flag is not None else None

    checked = check_lines(lines, set(), scan)
    return {
        "customer_id": customer_id, "month": month, "field": field, "key": key,
        "lines": checked, "checked": len(checked), "total_lines": len(lines),
        "duplicates": likely_duplicates(lines),
    }


def with_overrides(scanned: dict, overridden: set[str]) -> dict:
    """The scanned lines with today's corrections applied, what is at stake, and
    what an assistant would do with each by the demo's existing thresholds."""
    checked = apply_overrides(scanned["lines"], overridden)
    # The copies after the first are the possible double payments.
    copies = {i for d in scanned["duplicates"] for i in d["invoice_ids"][1:]}
    for item in checked:
        item["assistant"] = assistant_mode(item, item["line"]["invoice_id"] in copies)
    return {**scanned, "lines": checked, "at_stake": at_stake(checked, scanned["duplicates"]),
            "assistant_summary": assistant_summary(checked, copies),
            # The existing bars the modes rest on, so the page states them, not a copy.
            "assistant_bars": {"gl_autofill": GL_AUTOFILL, "review": REVIEW_THRESHOLD}}

"""The margin card for one tenant and month (ADR 0034, as decided 22.12).

A rolling three-month margin, with the range of its three monthly margins
and each month's own figure: a small company's month-to-month margin is
noisy, and a point alone would mislead. Margin needs revenue, and the
purchase fixture has none: it comes from the step-2 books (sales, payroll,
stock; ADR 0034/0035). Until those are loaded the card says so and shows no
number, because a margin computed from costs alone would be invented.

Materials count as used, not as bought: the month's materials expense is
`inventory.materials_expensed` (ADR 0035), and the materials purchase
invoices are left out of the month's costs.
"""

from collections import defaultdict

from src.account_groups import ACCOUNT_GROUP
from src import public_demo
from src.aito_client import AitoError
from src.spend_report import CAPEX_ACCOUNT, shift_month

NEEDS_STEP2 = ("needs step-2 data (ADR 0034): the sales, payroll and stock tables are not loaded, "
               "and a margin from costs alone would be invented")
MAX_ROWS = 50000
MATERIALS = {gl for gl, group in ACCOUNT_GROUP.items() if group == "Materials and goods"}


def _read(client, table: str, customer_id: str) -> list[dict]:
    result = client.search(table, {"customer_id": customer_id}, limit=MAX_ROWS)
    hits = result.get("hits", [])
    if result.get("total", len(hits)) > len(hits):
        raise RuntimeError(f"{table} for {customer_id}: {result['total']} rows, {len(hits)} returned")
    return hits


def margin_card(client, customer_id: str, month: str) -> dict:
    window = [shift_month(month, -2), shift_month(month, -1), month]
    try:
        sales = _read(client, "sales_invoices", customer_id)
        payroll = _read(client, "payroll", customer_id)
        inventory = _read(client, "inventory", customer_id)
        purchases = _read(client, "invoices", customer_id)
    except AitoError as exc:
        # Measured (scripts/probe_missing_table.py, v2.12.0 and v2.13.3): a
        # missing table is a 404 whose body has code "not_found". Anything
        # else is a failure, not "not loaded".
        if exc.status_code == 404 and '"not_found"' in str(exc.body):
            return {"available": False, "reason": NEEDS_STEP2}
        return {"available": False, "reason": "could not read the books: " + public_demo.error_text(exc)}
    if not sales:
        return {"available": False, "reason": NEEDS_STEP2}

    revenue, costs = defaultdict(float), defaultdict(float)
    present = {"sales": set(), "payroll": set(), "inventory": set(), "purchases": set()}
    for s in sales:
        revenue[s["invoice_date"][:7]] += float(s["amount"])
        present["sales"].add(s["invoice_date"][:7])
    for p in payroll:
        costs[p["date"][:7]] += float(p["amount"])
        present["payroll"].add(p["date"][:7])
    for r in inventory:
        costs[r["month"]] += float(r["materials_expensed"])
        present["inventory"].add(r["month"])
    for inv in purchases:
        present["purchases"].add(inv["invoice_date"][:7])
        if inv.get("routed", True) and inv["gl_code"] != CAPEX_ACCOUNT and inv["gl_code"] not in MATERIALS:
            costs[inv["invoice_date"][:7]] += float(inv["amount"])

    # A missing table for a month would count its costs as zero and show an
    # inflated, plausible margin: every part of the books must be there.
    for m in window:
        missing = [part for part, months in present.items() if m not in months]
        if missing:
            return {"available": False, "reason": f"books incomplete for {m}: no {', '.join(missing)}"}

    months = [{"month": m, "revenue": round(revenue[m], 2), "costs": round(costs[m], 2),
               "margin_pct": None if revenue[m] <= 0 else round(100 * (revenue[m] - costs[m]) / revenue[m], 1)}
              for m in window]
    total_revenue = sum(revenue[m] for m in window)
    if total_revenue <= 0:
        return {"available": False, "reason": f"no sales in the three months to {month}"}
    rolling = round(100 * (total_revenue - sum(costs[m] for m in window)) / total_revenue, 1)
    monthly = [m["margin_pct"] for m in months if m["margin_pct"] is not None]
    return {"available": True, "month": month, "rolling_3m_pct": rolling,
            "range_low_pct": min(monthly), "range_high_pct": max(monthly), "months": months,
            "basis": "rolling 3 months; materials as used (ADR 0035); invoices not yet coded are left out; "
                     "generated sales calibrated to Statistics Finland's industry figures (ADR 0034)"}

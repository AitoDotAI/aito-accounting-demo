#!/usr/bin/env python3
"""Generate the books beyond spend for every tenant (ADR 0034).

    uv run python data/generate_books.py            # writes data/books/*.json

Reads the existing fixture (data/customers.json, data/invoices.json) and
the published ratios in data/sources/, and writes sales invoices, receipts,
payroll, budgets, opening balances and a per-tenant profile naming the
source row used. It loads nothing into Aito: that is a separate, deliberate
step, and on the shared instance it is Antti's call.

It also prints the acceptance checks of ADR 0034 over every tenant, so a
reader sees what the run produced before anything uses it.
"""

import json
import statistics
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data.books_model import COST_LINE, generate_books, load_seasonality, load_statement_rows  # noqa: E402

DATA = Path(__file__).resolve().parent
OUT = DATA / "books"
TABLES = ("sales_invoices", "receipts", "payroll", "budgets", "inventory")


def main() -> int:
    customers = json.load(open(DATA / "customers.json"))
    invoices = json.load(open(DATA / "invoices.json"))
    statements, seasonality = load_statement_rows(), load_seasonality()
    by_tenant = defaultdict(list)
    for inv in invoices:
        by_tenant[inv["customer_id"]].append(inv)

    out = {t: [] for t in TABLES}
    profiles, openings, checks = [], [], []
    for customer in customers:
        books = generate_books(customer, by_tenant[customer["customer_id"]], statements, seasonality)
        for t in TABLES:
            out[t].extend(books[t])
        profiles.append(books["profile"])
        openings.append(books["opening_balance"])
        checks.append(acceptance(books, by_tenant[customer["customer_id"]]))

    OUT.mkdir(exist_ok=True)
    for name, rows in {**out, "profiles": profiles, "opening_balances": openings}.items():
        with open(OUT / f"{name}.json", "w") as f:
            json.dump(rows, f, ensure_ascii=False)
        print(f"  {name}: {len(rows):,} rows")
    return report(checks)


def acceptance(books: dict, purchases: list[dict]) -> dict:
    """ADR 0034's checks for one tenant: margin per year, and days to collect."""
    revenue, cost = defaultdict(float), defaultdict(float)
    for s in books["sales_invoices"]:
        revenue[s["invoice_date"][:7]] += s["amount"]
    # Materials count as expensed on use (ADR 0035); the rest as invoiced.
    for p in purchases:
        if p.get("routed", True) and p["gl_code"] != "1600" and COST_LINE.get(p["gl_code"]) != "materials":
            cost[p["invoice_date"][:7]] += float(p["amount"])
    for r in books["inventory"]:
        cost[r["month"]] += r["materials_expensed"]
    for p in books["payroll"]:
        cost[p["date"][:7]] += p["amount"]
    months = sorted(revenue)
    margins = []
    for i in range(0, len(months), 12):
        year = months[i:i + 12]
        r = sum(revenue[m] for m in year)
        margins.append(100 * (r - sum(cost[m] for m in year)) / r)
    paid = {r["sale_id"]: r["date"] for r in books["receipts"]}
    days = [(date.fromisoformat(paid[s["sale_id"]]) - date.fromisoformat(s["invoice_date"])).days
            for s in books["sales_invoices"] if s["sale_id"] in paid]
    profile = books["profile"]
    monthly_margins = [100 * (revenue[m] - cost[m]) / revenue[m] for m in months]
    rolling = [100 * (sum(revenue[m] for m in months[i - 2:i + 1]) - sum(cost[m] for m in months[i - 2:i + 1]))
               / sum(revenue[m] for m in months[i - 2:i + 1]) for i in range(2, len(months))]
    return {"customer_id": profile["customer_id"], "tol": profile["tol"],
            "published": profile["ebitda_pct"], "margins": margins,
            "days_to_collect": statistics.median(days),
            "monthly_spread": statistics.pstdev(monthly_margins),
            "rolling_spread": statistics.pstdev(rolling),
            "stock_raised": books["opening_balance"]["stock_raised_by"] > 0}


def report(checks: list[dict]) -> int:
    worst = max(checks, key=lambda c: max(abs(m - c["published"]) for m in c["margins"]))
    off = max(abs(m - worst["published"]) for m in worst["margins"])
    print(f"  EBITDA: largest yearly gap to the published margin {off:.2f} pp "
          f"({worst['customer_id']}, {worst['tol']})")
    bands = {"G47": (0, 7), "M": (40, 65)}
    failures = [c for c in checks if max(abs(m - c["published"]) for m in c["margins"]) > 1.5]
    for c in checks:
        low, high = next((b for k, b in bands.items() if c["tol"].startswith(k)), (20, 35))
        if not low <= c["days_to_collect"] <= high:
            failures.append(c)
    medians = [c["days_to_collect"] for c in checks]
    print(f"  days to collect: median of tenants {statistics.median(medians)}, "
          f"range {min(medians)}-{max(medians)}")
    for c in failures:
        print(f"  FAIL {c['customer_id']} {c['tol']}: margins {[round(m, 2) for m in c['margins']]} "
              f"vs {c['published']}, days to collect {c['days_to_collect']}")
    spreads = sorted(c["monthly_spread"] for c in checks)
    rolling = sorted(c["rolling_spread"] for c in checks)
    print(f"  monthly EBITDA % spread (std): median {statistics.median(spreads):.1f} pp, "
          f"rolling 3 months {statistics.median(rolling):.1f} pp")
    print(f"  opening stock raised above the industry's days for {sum(c['stock_raised'] for c in checks)} tenants")
    print("  acceptance:", "PASS" if not failures else f"{len(failures)} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Generate groups and intercompany lines for the tenants (ADR 0036).

    uv run python data/generate_books.py    # first: revenue, materials, profiles
    uv run python data/generate_groups.py   # writes data/books/groups.json, intercompany_*.json
    uv run python data/generate_groups.py --shared-services   # draft: adds monthly recharges

Reads the fixture and data/books/, writes groups and intercompany pairs,
and prints ADR 0036's checks: the grouped share of spend against StatFin
13w9, the share of tenants that gives (stated, not matched), and how many
elimination differences each reason produces. It loads nothing into Aito.
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data.books_model import CAPEX_ACCOUNT  # noqa: E402
from data.groups_model import (  # noqa: E402
    GROUP_TURNOVER_SHARE, form_groups, group_member_rows, ic_pairs_table, intercompany_pairs)
from src.consolidation import consolidate  # noqa: E402

DATA = Path(__file__).resolve().parent
BOOKS = DATA / "books"


def main(argv: list[str]) -> int:
    shared_services = "--shared-services" in argv
    customers = json.load(open(DATA / "customers.json"))
    spend = defaultdict(float)
    for inv in json.load(open(DATA / "invoices.json")):
        if inv["routed"] and inv["gl_code"] != CAPEX_ACCOUNT:
            spend[inv["customer_id"]] += float(inv["amount"])
    revenue = defaultdict(lambda: defaultdict(float))
    for s in json.load(open(BOOKS / "sales_invoices.json")):
        revenue[s["customer_id"]][s["invoice_date"][:7]] += s["amount"]
    materials = defaultdict(dict)
    for r in json.load(open(BOOKS / "inventory.json")):
        materials[r["customer_id"]][r["month"]] = r["materials_purchased"]
    industries = {p["customer_id"]: p["tol"] for p in json.load(open(BOOKS / "profiles.json"))}

    names = {c["customer_id"]: c["name"] for c in customers}
    groups = form_groups(customers, spend)
    sales, purchases = [], []
    for g in groups:
        s, p = intercompany_pairs(g, {m: dict(revenue[m]) for m in g["members"]}, industries, materials, names,
                                  shared_services=shared_services)
        sales += s
        purchases += p

    pairs = ic_pairs_table(sales, purchases, names)
    for name, rows in (("groups", groups), ("ic_group_members", group_member_rows(groups)),
                       ("intercompany_sales", sales), ("intercompany_purchases", purchases),
                       ("ic_pairs", pairs)):
        with open(BOOKS / f"{name}.json", "w") as f:
            json.dump(rows, f, ensure_ascii=False)
        print(f"  {name}: {len(rows):,} rows")

    grouped = {m for g in groups for m in g["members"]}
    share = sum(spend[m] for m in grouped) / sum(spend.values())
    print(f"  grouped share of spend {share:.1%} (StatFin 13w9: {GROUP_TURNOVER_SHARE:.1%}); "
          f"{len(groups)} groups, {len(grouped)} of {len(customers)} tenants "
          f"({len(grouped) / len(customers):.0%}) belong to a group")

    reasons, identity_failures = Counter(), 0
    for g in groups:
        months = sorted({m for member in g["members"] for m in revenue[member]})
        for month in months:
            # Members' revenue and costs here are the intercompany lines only:
            # the identity checked is that elimination removes exactly what
            # both sides booked.
            members = {m: {"revenue": sum(s["amount"] for s in sales if s["seller"] == m and s["booked"][:7] == month),
                           "costs": sum(p["amount"] for p in purchases if p["buyer"] == m and p["booked"][:7] == month)}
                       for m in g["members"]}
            result = consolidate(month, members, [s for s in sales if s["seller"] in g["members"]],
                                 [p for p in purchases if p["buyer"] in g["members"]])
            unmatched_sales = sum(d["seller_amount"] or 0 for d in result["differences"] if d["reason"] == "timing")
            amount_gaps = sum((d["seller_amount"] or 0) - (d["buyer_amount"] or 0)
                              for d in result["differences"] if d["reason"] == "amount")
            if abs(result["revenue"] - unmatched_sales - amount_gaps) > 0.05:
                identity_failures += 1
            reasons.update(d["reason"] for d in result["differences"])
    print(f"  elimination differences by reason (before matching): {dict(reasons)}")
    unreferenced = sum(1 for p in purchases if not p["ic_reference"])
    print(f"  purchases without a shared reference: {unreferenced} of {len(purchases)}; "
          f"training pairs for the matcher: {len(pairs)} ({sum(r['is_match'] for r in pairs)} matches)")
    ok = abs(share - GROUP_TURNOVER_SHARE) <= 0.02 and identity_failures == 0
    print(f"  identity failures: {identity_failures}")
    print("  acceptance:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

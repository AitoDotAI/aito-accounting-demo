"""Probe: can `_relate` say what is unusual in one tenant's month? (ADR 0033)

Before the CFO view builds on it, this checks on a throwaway local engine:

1. Does a range on the String column `invoice_date` (`$gte` / `$lt`) select
   exactly the month's rows? If yes, "this month" needs no schema change.
2. Does the same month written as a `period` field ("YYYY-MM") select them?
3. With "this month GIVEN this tenant" as an `$on` proposition, does
   `relate: ["vendor"]` rank a vendor that is new in that month first,
   with lift above 1, even when another tenant buys from it every month?
   The second tenant is there to show whether the lift is the tenant's own
   or polluted by every tenant's base rate.
4. Can the scope be two conditions (this tenant AND booked, i.e. `routed`)?
   Unbooked invoices are added to the tenant's target month; with the
   two-condition scope the result must match a probe without them.

Synthetic rows only. The engine must be on loopback: the script refuses any
other URL, so it can never write to a shared instance.
"""

import json
import os
import random
import sys
import urllib.error
import urllib.request
from urllib.parse import urlparse

BASE = os.environ.get("AITO_PROBE_URL", "http://127.0.0.1:19851")
if urlparse(BASE).hostname not in ("127.0.0.1", "localhost", "::1"):
    sys.exit(f"refusing a non-loopback engine: {BASE}")

TABLE = "probe_invoices"
TENANT, OTHER = "CUST-A", "CUST-B"
MONTHS = [f"2025-{m:02d}" for m in range(5, 13)] + [f"2026-{m:02d}" for m in range(1, 5)]
TARGET_MONTH = "2026-03"
NEW_VENDOR = "Uusi Toimittaja Oy"
REGULARS = ["Kesko Oyj", "Telia Finland Oyj", "Fazer Oy", "Lassila & Tikanoja Oyj", "Elisa Oyj"]


def call(method, path, body=None):
    request = urllib.request.Request(
        f"{BASE}/api/v2{path}", method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(errors="replace")[:600]


def rows():
    rng = random.Random(42)
    out = []
    for tenant in (TENANT, OTHER):
        for month in MONTHS:
            for i in range(40):
                vendor = rng.choice(REGULARS)
                # The other tenant buys from the new vendor every month; this
                # tenant only in the target month, where it is a quarter of the rows.
                if tenant == OTHER and i < 10:
                    vendor = NEW_VENDOR
                if tenant == TENANT and month == TARGET_MONTH and i < 10:
                    vendor = NEW_VENDOR
                out.append({
                    "invoice_id": f"{tenant}-{month}-{i:03d}",
                    "customer_id": tenant,
                    "vendor": vendor,
                    "invoice_date": f"{month}-{rng.randint(1, 28):02d}",
                    "period": month,
                    "amount": round(rng.uniform(50, 5000), 2),
                    "routed": True,
                })
    # Not yet booked: 60 more rows of regular vendors in the tenant's target month.
    for i in range(60):
        out.append({
            "invoice_id": f"{TENANT}-{TARGET_MONTH}-pending-{i:03d}", "customer_id": TENANT,
            "vendor": rng.choice(REGULARS), "invoice_date": f"{TARGET_MONTH}-{rng.randint(1, 28):02d}",
            "period": TARGET_MONTH, "amount": round(rng.uniform(50, 5000), 2), "routed": False,
        })
    return out


def count(where):
    status, body = call("POST", "/_query", {"from": TABLE, "where": where, "limit": 10000})
    if status != 200:
        return f"HTTP {status}: {body}"
    return len(body.get("hits", []))


def relate(where):
    status, body = call("POST", "/_query", {
        "from": TABLE, "where": where, "relate": ["vendor"],
        "select": ["related", "lift", "fs"], "orderBy": "lift", "limit": 10,
    })
    if status != 200:
        return f"HTTP {status}: {body}"
    return [{"related": h.get("related"), "lift": round(h.get("lift", 0), 3), "fs": h.get("fs")}
            for h in body.get("hits", [])]


def main():
    print("engine:", call("GET", "/schema")[0])
    columns = {
        "invoice_id": {"type": "String"}, "customer_id": {"type": "String"},
        "vendor": {"type": "String"}, "invoice_date": {"type": "String"},
        "period": {"type": "String"}, "amount": {"type": "Decimal"},
        "routed": {"type": "Boolean"},
    }
    print("create:", call("PUT", f"/schema/{TABLE}", {"type": "collection", "columns": columns}))
    data = rows()
    for start in range(0, len(data), 1000):
        status, body = call("POST", f"/data/{TABLE}/batch", data[start:start + 1000])
        if status >= 300:
            sys.exit(f"insert failed: HTTP {status}: {body}")
    print("optimize:", call("POST", f"/data/{TABLE}/optimize", {})[0])

    expected = sum(1 for r in data if r["customer_id"] == TENANT and r["period"] == TARGET_MONTH
                   and r["routed"])
    month_range = {"invoice_date": {"$gte": f"{TARGET_MONTH}-01", "$lt": "2026-04-01"}}
    results = {
        "expected_rows_in_tenant_month": expected,
        "1_date_range_rows": count({"customer_id": TENANT, "routed": True, **month_range}),
        "2_period_rows": count({"customer_id": TENANT, "routed": True, "period": TARGET_MONTH}),
        "3a_relate_range_on_tenant": relate({"$on": [month_range, {"customer_id": TENANT}]}),
        "3b_relate_period_on_tenant": relate({"$on": [{"period": TARGET_MONTH}, {"customer_id": TENANT}]}),
        # The unscoped form, for contrast: the month's condition with the
        # tenant as ordinary evidence, lifts against every tenant's base rate.
        "3c_relate_period_and_tenant_unscoped": relate({"customer_id": TENANT, "period": TARGET_MONTH}),
        # 3a-3c now include the 60 unbooked rows; these leave them out, and
        # should read as the first run did without them (lift 9.198, n=480).
        "4a_relate_range_on_tenant_and_booked": relate(
            {"$on": [month_range, {"$and": [{"customer_id": TENANT}, {"routed": True}]}]}),
        "4b_relate_range_on_tenant_and_booked_flat": relate(
            {"$on": [month_range, {"customer_id": TENANT, "routed": True}]}),
    }
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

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
5. The same on the v1 API (a legacy table): the demo runs v1 by default.
   Also: how many hits does `_relate` return without a `limit`?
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


def call(method, path, body=None, api="v2"):
    request = urllib.request.Request(
        f"{BASE}/api/{api}{path}", method=method,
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


def relate(where, api="v2", table=TABLE, limit=10):
    body = {"from": table, "where": where, "relate": ["vendor"],
            "select": ["related", "lift", "fs"], "orderBy": "lift"}
    if limit is not None:
        body["limit"] = limit
    status, body = call("POST", "/_query" if api == "v2" else "/_relate", body, api=api)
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
    # 5. The v1 API on a legacy table with the same rows.
    v1_table = "probe_invoices_v1"
    v1_columns = {name: dict(spec, nullable=False) for name, spec in columns.items()}
    print("v1 create:", call("PUT", f"/schema/{v1_table}", {"type": "table", "columns": v1_columns}, api="v1"))
    # 20 more vendors, once each, in an earlier month: enough distinct values
    # to see whether `_relate` caps its hits when no limit is given. (So n
    # is 500 here, not 480, and the lift differs a little from step 4.)
    v1_data = data + [{
        "invoice_id": f"{TENANT}-rare-{i:02d}", "customer_id": TENANT, "vendor": f"Harvinainen {i:02d} Oy",
        "invoice_date": "2025-06-15", "period": "2025-06", "amount": 100.0, "routed": True,
    } for i in range(20)]
    for start in range(0, len(v1_data), 1000):
        status, body = call("POST", f"/data/{v1_table}/batch", v1_data[start:start + 1000], api="v1")
        if status >= 300:
            sys.exit(f"v1 insert failed: HTTP {status}: {body}")
    status, body = call("POST", "/_search", {"from": v1_table, "where": {
        "customer_id": TENANT, "routed": True, **month_range}, "limit": 10000}, api="v1")
    results["5a_v1_date_range_rows"] = len(body.get("hits", [])) if status == 200 else f"HTTP {status}: {body}"
    results["5b_v1_relate_range_on_tenant_and_booked"] = relate(
        {"$on": [month_range, {"customer_id": TENANT, "routed": True}]}, api="v1", table=v1_table)
    # 5c: no limit at all. The fixture's months have up to ~50 vendors; if the
    # default is smaller, a vendor past it would silently read "not unusual".
    many = relate({"$on": [month_range, {"customer_id": TENANT, "routed": True}]},
                  api="v1", table=v1_table, limit=None)
    results["5c_v1_relate_hits_without_limit"] = len(many) if isinstance(many, list) else many
    many2 = relate({"$on": [month_range, {"customer_id": TENANT, "routed": True}]}, limit=None)
    # 5e: one _search for every row of the table (1,060 here). The CFO view
    # reads a tenant's whole history this way (16,000 rows for the largest).
    for api, table in (("v1", v1_table), ("v2", TABLE)):
        path = "/_search" if api == "v1" else "/_query"
        status, body = call("POST", path, {"from": table, "where": {}, "limit": 50000}, api=api)
        results[f"5e_{api}_search_all_rows"] = (
            {"hits": len(body.get("hits", [])), "total": body.get("total")} if status == 200
            else f"HTTP {status}: {body}")
    results["5d_v2_relate_hits_without_limit"] = len(many2) if isinstance(many2, list) else many2

    # 6. Capex is not spend: can the scope leave out one account with $not?
    # A copy of the v2 table plus 20 capex rows (gl_code 1600) from one
    # vendor in the tenant's target month. With the account excluded the
    # result must read as step 4a (lift 9.198, fCondition 40); without, the
    # capex vendor shows up and the month is 60 rows.
    capex_table = "probe_invoices_capex"
    capex_columns = dict(columns, gl_code={"type": "String"})
    print("capex create:", call("PUT", f"/schema/{capex_table}", {"type": "collection", "columns": capex_columns}))
    capex_data = [dict(r, gl_code="4400") for r in data] + [{
        "invoice_id": f"{TENANT}-capex-{i:02d}", "customer_id": TENANT, "vendor": "Dell Oy",
        "invoice_date": f"{TARGET_MONTH}-20", "period": TARGET_MONTH, "amount": 2000.0,
        "routed": True, "gl_code": "1600",
    } for i in range(20)]
    for start in range(0, len(capex_data), 1000):
        status, body = call("POST", f"/data/{capex_table}/batch", capex_data[start:start + 1000])
        if status >= 300:
            sys.exit(f"capex insert failed: HTTP {status}: {body}")
    call("POST", f"/data/{capex_table}/optimize", {})
    scope = {"customer_id": TENANT, "routed": True}
    results["6a_relate_with_capex_in_scope"] = relate(
        {"$on": [month_range, scope]}, table=capex_table)
    results["6b_relate_capex_excluded_not"] = relate(
        {"$on": [month_range, {**scope, "gl_code": {"$not": "1600"}}]}, table=capex_table)
    results["6c_relate_capex_excluded_and_not"] = relate(
        {"$on": [month_range, {"$and": [{"customer_id": TENANT}, {"routed": True},
                                        {"$not": {"gl_code": "1600"}}]}]}, table=capex_table)
    # 6d: the exact body the app's v2 client sends (as_conjunction of the flat scope).
    results["6d_relate_capex_excluded_as_the_client_sends_it"] = relate(
        {"$on": [month_range, {"$and": [{"customer_id": TENANT}, {"routed": True},
                                        {"gl_code": {"$not": "1600"}}]}]}, table=capex_table)

    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

"""Probe: can Aito pair intercompany lines that share no reference? (ADR 0036)

A group's sellers and buyers describe the same line in their own words.
History (15 months of reconciled pairs) is loaded with each purchase linked
to its sale; the last 3 months' purchases are then matched against the open
sales by `_predict` on the link, the payment-matching pattern from the
cheatsheet (candidates confined with `$or` on the linked key).

Reported against a plain rule (same counterparty and kind, closest amount,
then closest date), so what Aito adds is measured, not assumed, and broken
down by the kind of pair: clean, crossed a month end, or amount differs.

Synthetic rows only, on a loopback engine: the script refuses any other URL.
"""

import json
import os
import random
import sys
import urllib.error
import urllib.request
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from data.groups_model import ASSUMPTIONS, OECD_LOW_VALUE_MARKUP  # noqa: E402

BASE = os.environ.get("AITO_PROBE_URL", "http://127.0.0.1:19851")
if urlparse(BASE).hostname not in ("127.0.0.1", "localhost", "::1"):
    sys.exit(f"refusing a non-loopback engine: {BASE}")

PARENT = ("P", "Tähti Group Oy")
SUBS = [("S1", "Tähti Chemicals Oyj"), ("S2", "Tähti Plastics Oy"), ("S3", "Tähti Retail Oy"),
        ("S4", "Tähti Networks Oy"), ("S5", "Tähti Services Oy")]
MAKER, TRADER = "S1", "S3"
MONTHS = [f"{2025 + (m - 1) // 12}-{(m - 1) % 12 + 1:02d}" for m in range(1, 19)]
TEST_FROM = MONTHS[15]
IT_RECHARGE = 1250.00        # the same every month: the hard case for an amount rule


def call(method, path, body=None, api="v2"):
    request = urllib.request.Request(f"{BASE}/api/{api}{path}", method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(errors="replace")[:600]


def lines():
    rng = random.Random(7)
    names = dict([PARENT, *SUBS])
    sales, purchases = [], []
    low, high = ASSUMPTIONS["booking_lag_days"]["value"]

    def pair(kind, seller, buyer, month, amount, seller_text, buyer_text):
        sale_id = f"SALE-{len(sales):04d}"
        issued = date.fromisoformat(f"{month}-{rng.randint(1, 28):02d}")
        booked = issued + timedelta(days=rng.randint(low, high))
        buyer_amount = amount
        if rng.random() < ASSUMPTIONS["amount_mismatch_share"]["value"] * 3:   # more cases to see
            buyer_amount = round(amount * rng.uniform(0.9, 0.98), 2)
        sales.append({"ic_sale_id": sale_id, "seller": seller, "buyer": buyer, "kind": kind,
                      "amount": round(amount, 2), "issued": issued.isoformat(), "description": seller_text})
        purchases.append({"purchase_id": f"PUR-{len(purchases):04d}", "buyer": buyer, "counterparty": seller,
                          "counterparty_name": names[seller], "kind": kind, "amount": buyer_amount,
                          "booked": booked.isoformat(), "description": buyer_text, "true_sale": sale_id,
                          "crossed_month": booked.isoformat()[:7] != issued.isoformat()[:7],
                          "amount_differs": buyer_amount != round(amount, 2)})

    for month in MONTHS:
        mm, yy = month[5:], month[2:4]
        for sub, sub_name in SUBS:
            revenue = rng.uniform(80_000, 140_000)
            fee = revenue * ASSUMPTIONS["management_fee_share"]["value"] * (1 + OECD_LOW_VALUE_MARKUP)
            pair("management fee", "P", sub, month, fee,
                 f"Konsernipalvelut {month} / {sub_name}", f"{PARENT[1].upper()} KONSERNIPALVELUMAKSU {mm}/{yy}")
            pair("it recharge", "P", sub, month, IT_RECHARGE,
                 f"IT-palvelut {month} / {sub_name}", f"{PARENT[1].upper()} IT-PALVELUT {mm}/{yy}")
        for lot in range(rng.randint(1, 3)):
            pair("goods", MAKER, TRADER, month, rng.uniform(5_000, 20_000),
                 f"Tavaraerä {month} tilaus {rng.randint(10000, 99999)}",
                 f"{names[MAKER].upper()} TAVARA {mm}/{yy}")
    return sales, purchases


def main():
    sales, purchases = lines()
    sale_cols = {"ic_sale_id": {"type": "String"}, "seller": {"type": "String"}, "buyer": {"type": "String"},
                 "kind": {"type": "String"}, "amount": {"type": "Decimal"}, "issued": {"type": "String"},
                 "description": {"type": "Text"}}
    purchase_cols = {"purchase_id": {"type": "String"}, "buyer": {"type": "String"},
                     "counterparty": {"type": "String"}, "counterparty_name": {"type": "Text"},
                     "kind": {"type": "String"}, "amount": {"type": "Decimal"}, "booked": {"type": "String"},
                     "description": {"type": "Text"},
                     "ic_sale": {"type": "String", "link": "ic_sales.ic_sale_id"}}
    print("sales:", call("PUT", "/schema/ic_sales", {"type": "collection", "columns": sale_cols})[0])
    print("purchases:", call("PUT", "/schema/ic_purchases", {"type": "collection", "columns": purchase_cols})[0])
    status, body = call("POST", "/data/ic_sales/batch", sales)
    assert status < 300, body
    history = [p for p in purchases if p["booked"][:7] < TEST_FROM]
    test = [p for p in purchases if p["booked"][:7] >= TEST_FROM]
    keep = set(purchase_cols) - {"ic_sale"}
    status, body = call("POST", "/data/ic_purchases/batch",
                        [{**{k: v for k, v in p.items() if k in keep}, "ic_sale": p["true_sale"]} for p in history])
    assert status < 300, body
    call("POST", "/data/ic_sales/optimize", {})
    call("POST", "/data/ic_purchases/optimize", {})

    linked = {p["true_sale"] for p in history}
    by_id = {s["ic_sale_id"]: s for s in sales}
    results = []
    for p in test:
        booked = date.fromisoformat(p["booked"])
        candidates = [s for s in sales if s["buyer"] == p["buyer"] and s["ic_sale_id"] not in linked
                      and booked - timedelta(days=45) <= date.fromisoformat(s["issued"]) <= booked]
        ids = sorted(s["ic_sale_id"] for s in candidates)
        if p["true_sale"] not in ids:
            results.append({**p, "aito": None, "rule": None, "candidates": len(ids), "p": None})
            continue
        where = {"buyer": p["buyer"], "counterparty": p["counterparty"], "kind": p["kind"],
                 "amount": p["amount"], "description": p["description"],
                 "counterparty_name": p["counterparty_name"],
                 "ic_sale.ic_sale_id": {"$or": ids}}
        status, body = call("POST", "/_query", {"from": "ic_purchases", "where": where, "predict": "ic_sale",
                                                "select": ["$p", "$value"], "limit": 3})
        hits = body.get("hits", []) if status == 200 else []
        top = hits[0] if hits else {}
        aito = top.get("$value") if isinstance(top.get("$value"), str) else (top.get("$value") or {}).get("ic_sale_id")
        same = [s for s in candidates if s["seller"] == p["counterparty"] and s["kind"] == p["kind"]] or candidates
        rule = min(same, key=lambda s: (abs(s["amount"] - p["amount"]),
                                        abs((booked - date.fromisoformat(s["issued"])).days)))["ic_sale_id"]
        results.append({**p, "aito": aito, "rule": rule, "candidates": len(ids), "p": top.get("$p"),
                        "status": status, "raw_top": top if status == 200 else body})
    linked_test = [r for r in results if r["aito"] is not None or r["rule"] is not None]

    def rate(rows, who):
        return f"{sum(r[who] == r['true_sale'] for r in rows)}/{len(rows)}" if rows else "0/0"

    kinds = {"all": linked_test,
             "clean": [r for r in linked_test if not r["crossed_month"] and not r["amount_differs"]],
             "crossed a month end": [r for r in linked_test if r["crossed_month"]],
             "amount differs": [r for r in linked_test if r["amount_differs"]],
             "it recharge (same amount monthly)": [r for r in linked_test if r["kind"] == "it recharge"]}
    report = {"history_pairs": len(history), "test_purchases": len(test),
              "true_sale_not_among_candidates": len(results) - len(linked_test),
              "by_kind": {k: {"aito": rate(v, "aito"), "rule": rate(v, "rule")} for k, v in kinds.items()},
              "aito_wrong": [{k: r[k] for k in ("purchase_id", "kind", "amount", "booked", "true_sale", "aito",
                                                 "rule", "p", "crossed_month", "amount_differs", "candidates")}
                             for r in linked_test if r["aito"] != r["true_sale"]][:15],
              "p_of_correct_top": sorted(round(r["p"], 3) for r in linked_test
                                         if r["aito"] == r["true_sale"] and r["p"] is not None)[::5],
              "first_raw_top": linked_test[0].get("raw_top") if linked_test else None,
              "statuses": dict(Counter(r.get("status") for r in linked_test))}
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

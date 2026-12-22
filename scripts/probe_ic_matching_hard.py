"""The hard intercompany matching probe, as pre-registered.

docs/notes/ic-matching-preregistration.md fixes the setup, both arms and the
decision rule; this script implements exactly that, and prints the measures
and the decision. Synthetic rows only, on a loopback engine: the script
refuses any other URL.
"""

import json
import math
import os
import random
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import date, timedelta
from urllib.parse import urlparse

BASE = os.environ.get("AITO_PROBE_URL", "http://127.0.0.1:19851")
if urlparse(BASE).hostname not in ("127.0.0.1", "localhost", "::1"):
    sys.exit(f"refusing a non-loopback engine: {BASE}")

rng = random.Random(20261222)

PARENT = "P"
NAMES = {"P": "Tähti Group Oy", "S1": "Tähti Chemicals Oyj", "S2": "Tähti Plastics Oy",
         "S3": "Tähti Retail Oy", "S4": "Tähti Networks Oy", "S5": "Tähti Services Oy",
         "S6": "Tähti Logistics Oy", "S7": "Tähti Foods Oy"}
SUBS = [k for k in NAMES if k != PARENT]
MAKER, TRADER = "S1", "S3"
NAME_VARIANTS = {"P": ["TÄHTI GROUP OY", "Tähti Grp", "Tahti Group"],
                 "S1": ["TÄHTI CHEMICALS OYJ", "Tähti Chem", "Tahti Chemicals"]}
MONTHS = [f"{2024 + (m + 3) // 12}-{(m + 3) % 12 + 1:02d}" for m in range(1, 25)]   # 2024-05 .. 2026-04
TEST_FROM = MONTHS[18]                                                             # 2025-11
MONTH_FI = ["tammikuu", "helmikuu", "maaliskuu", "huhtikuu", "toukokuu", "kesäkuu", "heinäkuu",
            "elokuu", "syyskuu", "lokakuu", "marraskuu", "joulukuu"]
MONTH_EN = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
# (Finnish seller text, English name, clerk abbreviation, fixed amount or None)
RECHARGES = [("IT-lisenssit", "Microsoft 365 licences", "IT lis.", 1250.00),
             ("IT-tuki", "IT support", "IT-tuki", 1250.00),       # the same fixed amount as licences
             ("Toimitilat", "office rent share", "toimitila", 2400.00),
             ("Vakuutukset", "insurance", "vak.", None)]
FIXED_KINDS = {r[0] for r in RECHARGES if r[3] is not None}

# Clerk assumptions (pre-registered).
NAME_MISSING, TYPO, MISMATCH, SPLIT = 0.20, 0.10, 0.06, 0.05
ORDER_WHOLE, ORDER_TRUNCATED = 0.50, 0.30          # else missing


def call(method, path, body=None):
    request = urllib.request.Request(f"{BASE}/api/v2{path}", method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(errors="replace")[:600]


def typo(text):
    if len(text) < 6 or rng.random() >= TYPO:
        return text
    i = rng.randrange(1, len(text) - 2)
    if rng.random() < 0.5:
        return text[:i] + text[i + 1:]
    return text[:i] + text[i + 1] + text[i] + text[i + 2:]


def clerk_text(kind, seller, month, order):
    mm, yyyy = int(month[5:]), month[:4]
    if kind == "fee":
        body = rng.choice([f"KONS.PALV {mm}/{yyyy[2:]}", f"mgmt fee {MONTH_EN[mm - 1]}",
                           f"konsernipalvelumaksu {MONTH_FI[mm - 1]}", f"konsernipalvelut {mm:02d}/{yyyy[2:]}"])
    elif kind == "goods":
        r = rng.random()
        ref = order if r < ORDER_WHOLE else (order[:3] if r < ORDER_WHOLE + ORDER_TRUNCATED else "")
        body = rng.choice([f"tavara til {ref}", f"goods order {ref}", f"TAVARAERÄ {ref}"]).strip()
    else:
        fi, en, abbr, _ = next(r for r in RECHARGES if r[0] == kind)
        body = rng.choice([f"{abbr} {mm}/{yyyy[2:]}", f"{en} {MONTH_EN[mm - 1]}", f"{fi.lower()} {MONTH_FI[mm - 1]}"])
    name = "" if rng.random() < NAME_MISSING else rng.choice(NAME_VARIANTS[seller])
    return typo(f"{name} {body}".strip()), name == ""


def generate():
    sales, purchases = [], []

    def book(seller, buyer, kind, month, amount, seller_text, order=""):
        sale_id = f"SALE-{len(sales):05d}"
        issued = date.fromisoformat(f"{month}-{rng.randint(1, 28):02d}")
        sales.append({"ic_sale_id": sale_id, "seller": seller, "buyer": buyer, "amount": round(amount, 2),
                      "issued_month": month, "issued": issued.isoformat(), "description": seller_text,
                      "kind": kind})
        booked = issued + timedelta(days=rng.randint(0, 10))
        buyer_amount = round(amount, 2)
        differs = rng.random() < MISMATCH
        if differs:
            buyer_amount = round(amount * rng.uniform(0.90, 0.98), 2)
        parts = [buyer_amount]
        if kind == "goods" and rng.random() < SPLIT:
            first = round(buyer_amount * rng.uniform(0.3, 0.7), 2)
            parts = [first, round(buyer_amount - first, 2)]
        for part in parts:
            text, name_left_out = clerk_text(kind, seller, month, order)
            purchases.append({"purchase_id": f"PUR-{len(purchases):05d}", "buyer": buyer, "amount": part,
                              "booked": booked.isoformat(), "booked_month": booked.isoformat()[:7],
                              "description": text,
                              "true_sale": sale_id, "seller": seller,
                              "types": {"crossed a month end": booked.isoformat()[:7] != month,
                                        "amount differs": differs,
                                        "partial line": len(parts) > 1,
                                        "recurring fixed amount": kind in FIXED_KINDS,
                                        "seller name missing": name_left_out}})

    for month in MONTHS:
        mm, yyyy = int(month[5:]), month[:4]
        for sub in SUBS:
            fee = rng.uniform(80_000, 140_000) * 0.01 * 1.05
            book(PARENT, sub, "fee", month, fee, f"Konsernipalvelut {mm:02d}/{yyyy}")
            for fi, en, abbr, fixed in rng.sample(RECHARGES, rng.randint(2, 4)):
                book(PARENT, sub, fi, month, fixed if fixed else rng.uniform(300, 900), f"{fi} {mm:02d}/{yyyy}")
        for _ in range(rng.randint(3, 8)):
            order = str(rng.randint(10000, 99999))
            book(MAKER, TRADER, "goods", month, rng.uniform(2_000, 20_000), f"Tavaraerä, tilaus {order}", order)
    for p in purchases:
        p["types"]["clean"] = not any(p["types"][k] for k in (
            "crossed a month end", "amount differs", "partial line"))
    return sales, purchases


def tokens(text):
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return set(re.sub(r"[^a-z0-9]+", " ", text).split())


def rule_ranking(purchase, candidates):
    """The pre-registered rule: amount, date and shared words; ties by the closest date."""
    booked = date.fromisoformat(purchase["booked"])
    previous = (booked.replace(day=1) - timedelta(days=1)).isoformat()[:7]
    words = tokens(purchase["description"])
    scored = []
    for s in candidates:
        score = 0.0
        gap = abs(s["amount"] - purchase["amount"])
        if gap < 0.005:
            score += 3
        elif gap <= 0.02 * s["amount"]:
            score += 2
        elif gap <= 0.10 * s["amount"]:
            score += 1
        if s["issued_month"] in (purchase["booked_month"], previous):
            score += 1
        theirs = tokens(s["description"] + " " + NAMES[s["seller"]])
        shared = sum(1 for w in words if w in theirs or (w.isdigit() and len(w) >= 3
                                                          and any(t.startswith(w) for t in theirs)))
        score += min(3.0, 0.5 * shared)
        days = abs((booked - date.fromisoformat(s["issued"])).days)
        scored.append((-score, days, s["ic_sale_id"]))
    return [i for _, _, i in sorted(scored)]


def mcnemar_p(b, c):
    n, k = b + c, min(b, c)
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def main():
    sales, purchases = generate()
    sale_cols = {"ic_sale_id": {"type": "String"}, "seller": {"type": "String"}, "buyer": {"type": "String"},
                 "amount": {"type": "Decimal"}, "issued_month": {"type": "String"},
                 "description": {"type": "Text"}}
    purchase_cols = {"purchase_id": {"type": "String"}, "buyer": {"type": "String"},
                     "amount": {"type": "Decimal"}, "booked_month": {"type": "String"},
                     "description": {"type": "Text"}, "ic_sale": {"type": "String", "link": "ic_sales.ic_sale_id"}}
    print("schema:", call("PUT", "/schema/ic_sales", {"type": "collection", "columns": sale_cols})[0],
          call("PUT", "/schema/ic_purchases", {"type": "collection", "columns": purchase_cols})[0])
    status, body = call("POST", "/data/ic_sales/batch", [{k: s[k] for k in sale_cols} for s in sales])
    assert status < 300, body
    history = [p for p in purchases if p["booked_month"] < TEST_FROM]
    test = [p for p in purchases if p["booked_month"] >= TEST_FROM]
    rows = [{**{k: p[k] for k in purchase_cols if k != "ic_sale"}, "ic_sale": p["true_sale"]} for p in history]
    for start in range(0, len(rows), 1000):
        status, body = call("POST", "/data/ic_purchases/batch", rows[start:start + 1000])
        assert status < 300, body
    call("POST", "/data/ic_sales/optimize", {})
    call("POST", "/data/ic_purchases/optimize", {})

    linked = {p["true_sale"] for p in history}
    results = []
    for p in test:
        booked = date.fromisoformat(p["booked"])
        candidates = [s for s in sales if s["buyer"] == p["buyer"] and s["ic_sale_id"] not in linked
                      and booked - timedelta(days=60) <= date.fromisoformat(s["issued"]) <= booked]
        ids = sorted(s["ic_sale_id"] for s in candidates)
        where = {"buyer": p["buyer"], "description": p["description"], "amount": p["amount"],
                 "booked_month": p["booked_month"], "ic_sale.ic_sale_id": {"$or": ids}}
        status, body = call("POST", "/_query", {"from": "ic_purchases", "where": where, "predict": "ic_sale",
                                                "select": ["$p", "$value"], "limit": 3})
        assert status == 200, body
        hits = body.get("hits", [])
        aito = [h.get("$value") for h in hits]
        rule = rule_ranking(p, candidates)[:3]
        results.append({"purchase_id": p["purchase_id"], "true": p["true_sale"], "types": p["types"],
                        "candidates": len(ids), "in_candidates": p["true_sale"] in ids,
                        "aito": aito, "aito_p": hits[0]["$p"] if hits else None, "rule": rule,
                        "text": p["description"], "amount": p["amount"],
                        "true_text": next(s["description"] for s in sales if s["ic_sale_id"] == p["true_sale"])})

    def rate(rows, who, k):
        return round(sum(r["true"] in r[who][:k] for r in rows) / len(rows), 4) if rows else None

    types = ["clean", "crossed a month end", "amount differs", "partial line", "recurring fixed amount",
             "seller name missing"]
    by_type = {t: {"n": len(rs), "aito_top1": rate(rs, "aito", 1), "rule_top1": rate(rs, "rule", 1),
                   "aito_top3": rate(rs, "aito", 3), "rule_top3": rate(rs, "rule", 3)}
               for t in types for rs in [[r for r in results if r["types"][t]]]}
    bins = [(0, 0.5), (0.5, 0.8), (0.8, 0.95), (0.95, 1.01)]
    calibration = {f"{lo}-{min(hi, 1)}": {"n": len(rs), "top1_hit": rate(rs, "aito", 1)}
                   for lo, hi in bins for rs in [[r for r in results if r["aito_p"] is not None
                                                  and lo <= r["aito_p"] < hi]]}
    b = sum(r["aito"][:1] == [r["true"]] and r["rule"][:1] != [r["true"]] for r in results)
    c = sum(r["rule"][:1] == [r["true"]] and r["aito"][:1] != [r["true"]] for r in results)
    a1, r1 = rate(results, "aito", 1), rate(results, "rule", 1)
    p_value = mcnemar_p(b, c)
    gate_rows = [r for r in results if r["aito_p"] is not None and r["aito_p"] >= 0.80]
    gate_hit = rate(gate_rows, "aito", 1)
    report = {
        "history_purchases": len(history), "test_purchases": len(test),
        "true_sale_outside_candidates": sum(not r["in_candidates"] for r in results),
        "mean_candidates": round(sum(r["candidates"] for r in results) / len(results), 1),
        "overall": {"aito_top1": a1, "rule_top1": r1, "aito_top3": rate(results, "aito", 3),
                    "rule_top3": rate(results, "rule", 3)},
        "by_type": by_type, "calibration": calibration,
        "mcnemar": {"aito_only_right": b, "rule_only_right": c, "p": round(p_value, 5)},
        "decision": {
            "aito_beats_rule_on_this_engine": (a1 - r1) >= 0.05 and p_value < 0.05,
            "confidence_gate_holds": len(gate_rows) >= 20 and gate_hit is not None and gate_hit >= 0.95,
            "gate_rows": len(gate_rows), "gate_hit": gate_hit},
        "failures": [{k: r[k] for k in ("purchase_id", "true", "aito", "aito_p", "rule", "text", "true_text",
                                          "amount")} | {"types": [t for t in types if r["types"][t]]}
                     for r in results if r["aito"][:1] != [r["true"]] or r["rule"][:1] != [r["true"]]],
    }
    print(json.dumps(report, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()

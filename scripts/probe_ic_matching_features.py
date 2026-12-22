"""The second intercompany matching attempt, as pre-registered.

docs/notes/ic-matching-preregistration-2.md fixes the setup. The data, the
candidates and the rule come unchanged from probe_ic_matching_hard.py (same
generator and seed, so the same 217 test purchases). Arm 2 scores each
(purchase, candidate) pair from pair features with `_predict is_match` on a
labelled pairs table; arm 3 is the rule's choice gated by arm 2's score.
Synthetic rows only, loopback engine only.
"""

import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import probe_ic_matching_hard as hard  # noqa: E402  (the data, the rule; not edited)

KIND_KEYWORDS = [  # first match wins (pre-registered)
    ("fee", {"konserni", "kons", "mgmt", "fee", "management"}),
    ("goods", {"tavara", "goods", "til", "order"}),
    ("IT-lisenssit", {"lis", "licences", "licence", "microsoft", "365"}),
    ("IT-tuki", {"tuki", "support"}),
    ("Toimitilat", {"toimitila", "office", "rent"}),
    ("Vakuutukset", {"vak", "vakuutukset", "insurance"}),
]


def buyer_kind(text):
    # Keywords are stems: they match as token prefixes (amendment, before the run).
    words = hard.tokens(text)
    return next((kind for kind, keys in KIND_KEYWORDS
                 if any(w.startswith(key) for w in words for key in keys)), "unknown")


def pair_features(purchase, sale):
    gap = abs(sale["amount"] - purchase["amount"])
    if gap < 0.005:
        amount_diff = "exact"
    elif gap <= 0.01 * sale["amount"]:
        amount_diff = "le1"
    elif gap <= 0.05 * sale["amount"]:
        amount_diff = "le5"
    else:
        amount_diff = "more"
    days = (date.fromisoformat(purchase["booked"]) - date.fromisoformat(sale["issued"])).days
    lag = "0-3" if days <= 3 else "4-10" if days <= 10 else "11-30" if days <= 30 else "31+"
    kind = buyer_kind(purchase["description"])
    same_kind = "unknown" if kind == "unknown" else ("yes" if kind == sale["kind"] else "no")
    shared = len(hard.tokens(purchase["description"]) & hard.tokens(hard.NAMES[sale["seller"]]))
    return {"amount_diff": amount_diff, "lag": lag, "same_kind": same_kind,
            "name_overlap": "2+" if shared >= 2 else str(shared)}


def candidates_for(purchase, sales, linked):
    booked = date.fromisoformat(purchase["booked"])
    return [s for s in sales if s["buyer"] == purchase["buyer"] and s["ic_sale_id"] not in linked
            and booked - timedelta(days=60) <= date.fromisoformat(s["issued"]) <= booked]


def operating_point(rows, min_precision=0.95):
    """Largest auto-matched share, best scores first, with precision at least `min_precision`."""
    ranked = sorted(rows, key=lambda r: -r[0])
    best, right = 0, 0
    for i, (_, correct) in enumerate(ranked, 1):
        right += correct
        if right / i >= min_precision:
            best = i
    return round(best / len(rows), 4) if rows else None


def main():
    sales, purchases = hard.generate()
    history = sorted((p for p in purchases if p["booked_month"] < hard.TEST_FROM), key=lambda p: p["booked"])
    test = [p for p in purchases if p["booked_month"] >= hard.TEST_FROM]
    pairs = []
    for p in history:
        # The 60-day window to the same buyer, without excluding linked sales,
        # so history is as hard as the test (amendment, before the run).
        for s in candidates_for(p, sales, set()):
            pairs.append({**pair_features(p, s), "is_match": s["ic_sale_id"] == p["true_sale"]})
    columns = {"amount_diff": {"type": "String"}, "lag": {"type": "String"}, "same_kind": {"type": "String"},
               "name_overlap": {"type": "String"}, "is_match": {"type": "Boolean"}}
    print("schema:", hard.call("PUT", "/schema/ic_pairs", {"type": "collection", "columns": columns})[0],
          "pairs:", len(pairs), "matches:", sum(r["is_match"] for r in pairs))
    for start in range(0, len(pairs), 1000):
        status, body = hard.call("POST", "/data/ic_pairs/batch", pairs[start:start + 1000])
        assert status < 300, body
    hard.call("POST", "/data/ic_pairs/optimize", {})

    linked = {p["true_sale"] for p in history}
    cache, results = {}, []
    for p in test:
        candidates = candidates_for(p, sales, linked)
        scored = []
        for s in candidates:
            features = pair_features(p, s)
            key = tuple(sorted(features.items()))
            if key not in cache:
                status, body = hard.call("POST", "/_query", {"from": "ic_pairs", "where": features,
                                                             "predict": "is_match", "select": ["$p", "$value"]})
                assert status == 200, body
                cache[key] = next((h["$p"] for h in body.get("hits", []) if h.get("$value") is True), 0.0)
            days = abs((date.fromisoformat(p["booked"]) - date.fromisoformat(s["issued"])).days)
            scored.append((cache[key], days, s["ic_sale_id"]))
        aito = [i for _, _, i in sorted(scored, key=lambda t: (-t[0], t[1]))]
        score = {i: sc for sc, _, i in scored}
        rule = hard.rule_ranking(p, candidates)
        results.append({"purchase_id": p["purchase_id"], "true": p["true_sale"], "types": p["types"],
                        "aito": aito[:3], "aito_p": score[aito[0]] if aito else None,
                        "rule": rule[:3], "hybrid_p": score.get(rule[0]) if rule else None,
                        "text": p["description"], "amount": p["amount"]})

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
    a1, r1, p_value = rate(results, "aito", 1), rate(results, "rule", 1), hard.mcnemar_p(b, c)

    hybrid = [(r["hybrid_p"] or 0.0, r["rule"][:1] == [r["true"]]) for r in results]
    aito_only = [(r["aito_p"] or 0.0, r["aito"][:1] == [r["true"]]) for r in results]

    def at(rows, threshold):
        auto = [ok for score, ok in rows if score >= threshold]
        return {"auto_rate": round(len(auto) / len(rows), 4), "auto_n": len(auto),
                "precision": round(sum(auto) / len(auto), 4) if auto else None}

    hybrid_at = at(hybrid, 0.80)
    report = {
        "pairs_table_rows": len(pairs), "distinct_feature_queries": len(cache),
        "test_purchases": len(results),
        "overall": {"aito_top1": a1, "rule_top1": r1, "aito_top3": rate(results, "aito", 3),
                    "rule_top3": rate(results, "rule", 3)},
        "by_type": by_type, "calibration_arm2": calibration,
        "mcnemar": {"aito_only_right": b, "rule_only_right": c, "p": round(p_value, 5)},
        "arm3_hybrid": {"at_0.80": hybrid_at, "auto_rate_at_precision_95_descriptive": operating_point(hybrid)},
        "arm2_alone": {"at_0.80": at(aito_only, 0.80),
                       "auto_rate_at_precision_95_descriptive": operating_point(aito_only)},
        "decision": {
            "arm2_beats_rule_on_this_engine": (a1 - r1) >= 0.05 and p_value < 0.05,
            "hybrid_is_the_product_story": hybrid_at["auto_n"] >= 20 and (hybrid_at["precision"] or 0) >= 0.95},
        "failures": [{k: r[k] for k in ("purchase_id", "true", "aito", "aito_p", "rule", "hybrid_p", "text",
                                          "amount")} | {"types": [t for t in types if r["types"][t]]}
                     for r in results if r["aito"][:1] != [r["true"]] or r["rule"][:1] != [r["true"]]],
    }
    print(json.dumps(report, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()

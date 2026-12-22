"""COA mapping attempt 3, as pre-registered (docs/notes/coa-mapping-preregistration-3.md).

Arms: A1 (no account number), A2 (A1 plus `$knn` on the name), A3 (BM25's
top-5 re-ranked by A1's `$p`); baselines B1 and B2 unchanged from
probe_coa_mapping.py. Six primary comparisons, Holm-corrected. Fresh data
(seed "prereg3-2026-12-22"). Loopback engine only.
"""

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import probe_coa_mapping as first  # noqa: E402  (baselines, stats, engine calls; not edited)
from data.charts_model import SYSTEMS, entity_chart, mapping_history  # noqa: E402

SEED = "prereg3-2026-12-22"
NO_NUMBER = ["system", "country", "class_digit", "group2", "name", "normal_balance"]
ARMS = ("A1", "A2", "A3", "B1", "B2")


def ranked(where):
    status, body = first.call("POST", "/_query", {"from": "coa_history", "where": where,
                                                  "predict": "group_account", "select": ["$p", "$value"],
                                                  "limit": 30})
    if status != 200:
        return None, f"HTTP {status}: {body}"
    return [(h["$value"], h["$p"]) for h in body.get("hits", [])], None


def holm(pvalues: dict) -> dict:
    order = sorted(pvalues, key=pvalues.get)
    m, running, out = len(order), 0.0, {}
    for i, key in enumerate(order):
        running = max(running, min(1.0, (m - i) * pvalues[key]))
        out[key] = round(running, 5)
    return out


def main():
    history = mapping_history(30, first.HELD_OUT, numbering="drift", seed=SEED)
    test = [a for system, (country, _) in SYSTEMS.items() for i in range(15)
            for a in entity_chart(system, f"{country}-ENT-{i:02d}", numbering="drift", seed=SEED)]
    seen = {(r["system"], r["name"]) for r in history}
    meaning = defaultdict(set)
    for r in history:
        meaning[(r["system"], r["account_number"])].add(r["group_account"])

    columns = {c: {"type": "Text" if c == "name" else "String"} for c in first.FEATURES}
    columns["group_account"] = {"type": "String"}
    print("schema:", first.call("PUT", "/schema/coa_history", {"type": "collection", "columns": columns})[0])
    status, body = first.call("POST", "/data/coa_history/batch", [{c: r[c] for c in columns} for r in history])
    assert status < 300, body
    first.call("POST", "/data/coa_history/optimize", {})

    by_system = defaultdict(list)
    for r in history:
        by_system[r["system"]].append(r)
    index = {s: first.Bm25(rows) for s, rows in by_system.items()}

    a2_error = None
    results = []
    for a in test:
        base_where = {c: a[c] for c in NO_NUMBER}
        a1, error = ranked(base_where)
        assert a1 is not None, error
        a2 = None
        if a2_error is None:
            a2, a2_error = ranked({**base_where, "$knn": {"near": {"name": a["name"]}, "k": 5, "weight": 0.5}})
        b2 = first.b2(index, a)
        a1_p = dict(a1)
        candidates = b2[:5]
        scored = [(a1_p.get(g, 0.0), -i, g) for i, g in enumerate(candidates)]
        a3 = [g for _, _, g in sorted(scored, reverse=True)] if any(p > 0 for p, _, _ in scored) else candidates
        known = meaning.get((a["system"], a["account_number"]))
        results.append({
            "system": a["system"], "number": a["account_number"], "name": a["name"], "true": a["group_account"],
            "customised": a["customised"], "novel": a["customised"] and (a["system"], a["name"]) not in seen,
            "misleading_number": a["customised"] and bool(known) and a["group_account"] not in known,
            "A1": [g for g, _ in a1][:3], "A1_p": a1[0][1] if a1 else None,
            "A2": [g for g, _ in a2][:3] if a2 else [], "A2_p": a2[0][1] if a2 else None,
            "A3": a3[:3], "A3_p": a1_p.get(a3[0], 0.0) if a3 else None,
            "B1": first.b1(by_system, a), "B2": b2})

    arms = [arm for arm in ARMS if not (arm == "A2" and a2_error)]

    def rates(rows):
        return {arm: {"top1": first.wilson(sum(r[arm][:1] == [r["true"]] for r in rows), len(rows)),
                      "top3": first.wilson(sum(r["true"] in r[arm][:3] for r in rows), len(rows))}
                for arm in arms}

    subsets = {"customised (primary)": lambda r: r["customised"], "novel-name customised": lambda r: r["novel"],
               "number misleads": lambda r: r["misleading_number"], "base": lambda r: not r["customised"]}
    table = {}
    for label, keep in subsets.items():
        table[label] = rates([r for r in results if keep(r)])
        for system in SYSTEMS:
            table[f"{label} / {system}"] = rates([r for r in results if keep(r) and r["system"] == system])

    custom = [r for r in results if r["customised"]]

    def top1(arm):
        return sum(r[arm][:1] == [r["true"]] for r in custom) / len(custom)

    raw, counts = {}, {}
    for arm in ("A1", "A2", "A3"):
        if arm not in arms:
            continue
        for baseline in ("B1", "B2"):
            b = sum(r[arm][:1] == [r["true"]] and r[baseline][:1] != [r["true"]] for r in custom)
            c = sum(r[baseline][:1] == [r["true"]] and r[arm][:1] != [r["true"]] for r in custom)
            raw[f"{arm} vs {baseline}"] = first.mcnemar(b, c)
            counts[f"{arm} vs {baseline}"] = {f"{arm}_only_right": b, f"{baseline}_only_right": c,
                                              "diff_pp": round(100 * (top1(arm) - top1(baseline)), 1)}
    adjusted = holm(raw)
    comparisons = {k: {**counts[k], "p_raw": round(raw[k], 5), "p_holm": adjusted[k],
                       "beats": counts[k]["diff_pp"] >= 5 and adjusted[k] < 0.05} for k in raw}

    def calibration(arm):
        bins = [(0, 0.5), (0.5, 0.8), (0.8, 0.95), (0.95, 1.01)]
        rows = [r for r in custom if r[f"{arm}_p"] is not None]
        return {f"{lo}-{min(hi, 1)}": first.wilson(sum(r[arm][:1] == [r["true"]] for r in rs), len(rs))
                for lo, hi in bins for rs in [[r for r in rows if lo <= r[f"{arm}_p"] < hi]]}

    cal = {arm: calibration(arm) for arm in ("A1", "A2", "A3") if arm in arms}
    proposals = {arm: [b for b, v in cal[arm].items() if v and v[3] >= 30 and v[0] >= 0.95]
                 for arm in cal if comparisons.get(f"{arm} vs B2", {}).get("beats")}
    print(json.dumps({
        "seed": SEED, "history_rows": len(history), "test_accounts": len(results), "customised": len(custom),
        "novel": sum(r["novel"] for r in results), "misleading_number": sum(r["misleading_number"] for r in results),
        "a2_error": a2_error, "rates": table, "comparisons_customised": comparisons,
        "calibration_customised": cal, "threshold_proposals": proposals,
        "failures_customised": [r for r in custom if any(r[arm][:1] != [r["true"]] for arm in arms)],
    }, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()

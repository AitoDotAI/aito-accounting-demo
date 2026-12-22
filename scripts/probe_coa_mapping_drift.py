"""The COA-mapping probe on drifting sub-account numbers, as pre-registered.

docs/notes/coa-mapping-preregistration-2.md. The arms come unchanged from
probe_coa_mapping.py (the same Aito query, the same B1 and B2 code); only
the data differs: `numbering="drift"`. Loopback engine only.
"""

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import probe_coa_mapping as first  # noqa: E402  (the arms; not edited)
from data.charts_model import SYSTEMS, entity_chart, mapping_history  # noqa: E402


def main():
    history = mapping_history(30, first.HELD_OUT, numbering="drift")
    test = [a for system, (country, _) in SYSTEMS.items() for i in range(15)
            for a in entity_chart(system, f"{country}-ENT-{i:02d}", numbering="drift")]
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

    results = []
    for a in test:
        status, body = first.call("POST", "/_query", {"from": "coa_history", "where": {c: a[c] for c in first.FEATURES},
                                                      "predict": "group_account", "select": ["$p", "$value"],
                                                      "limit": 3})
        assert status == 200, body
        hits = body.get("hits", [])
        known = meaning.get((a["system"], a["account_number"]))
        results.append({"system": a["system"], "entity": a["entity_id"], "number": a["account_number"],
                        "name": a["name"], "true": a["group_account"], "customised": a["customised"],
                        "novel": a["customised"] and (a["system"], a["name"]) not in seen,
                        "misleading_number": a["customised"] and bool(known) and a["group_account"] not in known,
                        "A": [h["$value"] for h in hits], "A_p": hits[0]["$p"] if hits else None,
                        "B1": first.b1(by_system, a), "B2": first.b2(index, a)})

    def rates(rows):
        return {arm: {"top1": first.wilson(sum(r[arm][:1] == [r["true"]] for r in rows), len(rows)),
                      "top3": first.wilson(sum(r["true"] in r[arm][:3] for r in rows), len(rows))}
                for arm in ("A", "B1", "B2")}

    subsets = {"customised (primary)": lambda r: r["customised"], "novel-name customised": lambda r: r["novel"],
               "number misleads (reported only)": lambda r: r["misleading_number"],
               "base": lambda r: not r["customised"]}
    table = {}
    for label, keep in subsets.items():
        table[label] = rates([r for r in results if keep(r)])
        for system in SYSTEMS:
            table[f"{label} / {system}"] = rates([r for r in results if keep(r) and r["system"] == system])
    custom = [r for r in results if r["customised"]]
    paired = {}
    for baseline in ("B1", "B2"):
        b = sum(r["A"][:1] == [r["true"]] and r[baseline][:1] != [r["true"]] for r in custom)
        c = sum(r[baseline][:1] == [r["true"]] and r["A"][:1] != [r["true"]] for r in custom)
        paired[f"A vs {baseline}"] = {"A_only_right": b, f"{baseline}_only_right": c,
                                      "p": round(first.mcnemar(b, c), 5)}

    def calibration(rows):
        bins = [(0, 0.5), (0.5, 0.8), (0.8, 0.95), (0.95, 1.01)]
        return {f"{lo}-{min(hi, 1)}": first.wilson(sum(r["A"][:1] == [r["true"]] for r in rs), len(rs))
                for lo, hi in bins for rs in [[r for r in rows if r["A_p"] is not None and lo <= r["A_p"] < hi]]}

    def top1(rows, arm):
        return sum(r[arm][:1] == [r["true"]] for r in rows) / len(rows)

    decisions = {f"A beats {b}": (top1(custom, "A") - top1(custom, b)) >= 0.05 and paired[f"A vs {b}"]["p"] < 0.05
                 for b in ("B1", "B2")}
    cal_custom = calibration(custom)
    decisions["threshold can be proposed"] = any(v and v[3] >= 30 and v[0] >= 0.95 for v in cal_custom.values())
    print(json.dumps({"history_rows": len(history), "test_accounts": len(results), "customised": len(custom),
                      "novel": sum(r["novel"] for r in results),
                      "misleading_number": sum(r["misleading_number"] for r in results),
                      "rates": table, "paired_customised": paired, "calibration_customised": cal_custom,
                      "calibration_all": calibration(results), "decisions": decisions,
                      "failures_customised": [r for r in custom if r["A"][:1] != [r["true"]]
                                              or r["B1"][:1] != [r["true"]] or r["B2"][:1] != [r["true"]]]},
                     indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()

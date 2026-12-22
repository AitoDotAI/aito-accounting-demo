"""The COA-mapping probe, as pre-registered (docs/notes/coa-mapping-preregistration.md).

Arms: A Aito `_predict group_account`; B1 the two-digit rule; B2 BM25 name
similarity with number-prefix bonuses. Synthetic but sourced data from
data/charts_model.py; loopback engine only.
"""

import json
import math
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from data.charts_model import SYSTEMS, entity_chart, mapping_history  # noqa: E402

BASE = os.environ.get("AITO_PROBE_URL", "http://127.0.0.1:19851")
if urlparse(BASE).hostname not in ("127.0.0.1", "localhost", "::1"):
    sys.exit(f"refusing a non-loopback engine: {BASE}")

FEATURES = ["system", "country", "account_number", "class_digit", "group2", "name", "normal_balance"]
HELD_OUT = {f"{country}-ENT-{i:02d}" for country, _ in SYSTEMS.values() for i in range(15)}


def call(method, path, body=None):
    request = urllib.request.Request(f"{BASE}/api/v2{path}", method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(errors="replace")[:600]


def tokens(name):
    """Normalised tokens, each with whether it was abbreviated (ended in ".")."""
    out = []
    for raw in name.lower().split():
        clean = re.sub(r"[^a-z0-9]+", "", "".join(c for c in unicodedata.normalize("NFKD", raw)
                                                if not unicodedata.combining(c)))
        if clean:
            out.append((clean, raw.endswith(".")))
    return out


def b1(history_by_system, account):
    """Most often mapped group for the same two-digit group, then for the same
    class digit, filling the top-3 in that order (as registered)."""
    rows = history_by_system[account["system"]]
    ranked = []
    for key in ("group2", "class_digit"):
        counts = Counter(r["group_account"] for r in rows if r[key] == account[key])
        for g, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
            if g not in ranked:
                ranked.append(g)
    return ranked[:3]


class Bm25:
    def __init__(self, rows, k1=1.2, b=0.75):
        self.rows, self.k1, self.b = rows, k1, b
        self.docs = [[t for t, _ in tokens(r["name"])] for r in rows]
        self.avg = sum(len(d) for d in self.docs) / len(self.docs)
        df = Counter(t for d in self.docs for t in set(d))
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def score(self, query, i):
        doc = self.docs[i]
        total = 0.0
        for term, abbreviated in query:
            hits = [t for t in doc if t == term or (abbreviated and t.startswith(term))]
            if not hits:
                continue
            tf = len(hits)
            idf = max(self.idf.get(h, 0.0) for h in hits)
            total += idf * tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * len(doc) / self.avg))
        return total


def b2(index_by_system, account):
    index = index_by_system[account["system"]]
    query = tokens(account["name"])
    best = {}
    for i, row in enumerate(index.rows):
        s = index.score(query, i) + (1.0 if row["group2"] == account["group2"] else 0.0) \
            + (0.5 if row["class_digit"] == account["class_digit"] else 0.0)
        if s > best.get(row["group_account"], -1):
            best[row["group_account"]] = s
    return [g for g, _ in sorted(best.items(), key=lambda kv: (-kv[1], kv[0]))][:3]


def wilson(k, n, z=1.96):
    if n == 0:
        return None
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(k / n, 4), round(centre - half, 4), round(centre + half, 4), n]


def mcnemar(b, c):
    n, k = b + c, min(b, c)
    return 1.0 if n == 0 else min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def main():
    # Pinned to the numbering this run was registered and measured with.
    history = mapping_history(30, HELD_OUT, numbering="sequential")
    test = [a for system, (country, _) in SYSTEMS.items() for i in range(15)
            for a in entity_chart(system, f"{country}-ENT-{i:02d}", numbering="sequential")]
    seen = {(r["system"], r["name"]) for r in history}

    columns = {c: {"type": "Text" if c == "name" else "String"} for c in FEATURES}
    columns["group_account"] = {"type": "String"}
    print("schema:", call("PUT", "/schema/coa_history", {"type": "collection", "columns": columns})[0])
    status, body = call("POST", "/data/coa_history/batch", [{c: r[c] for c in columns} for r in history])
    assert status < 300, body
    call("POST", "/data/coa_history/optimize", {})

    by_system = defaultdict(list)
    for r in history:
        by_system[r["system"]].append(r)
    index = {s: Bm25(rows) for s, rows in by_system.items()}

    results = []
    for a in test:
        status, body = call("POST", "/_query", {"from": "coa_history", "where": {c: a[c] for c in FEATURES},
                                                "predict": "group_account", "select": ["$p", "$value"],
                                                "limit": 3})
        assert status == 200, body
        hits = body.get("hits", [])
        results.append({"system": a["system"], "entity": a["entity_id"], "number": a["account_number"],
                        "name": a["name"], "true": a["group_account"], "customised": a["customised"],
                        "novel": a["customised"] and (a["system"], a["name"]) not in seen,
                        "A": [h["$value"] for h in hits], "A_p": hits[0]["$p"] if hits else None,
                        "B1": b1(by_system, a), "B2": b2(index, a)})

    def rates(rows):
        return {arm: {"top1": wilson(sum(r[arm][:1] == [r["true"]] for r in rows), len(rows)),
                      "top3": wilson(sum(r["true"] in r[arm][:3] for r in rows), len(rows))}
                for arm in ("A", "B1", "B2")}

    subsets = {"customised (primary)": lambda r: r["customised"], "novel-name customised": lambda r: r["novel"],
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
        paired[f"A vs {baseline}"] = {"A_only_right": b, f"{baseline}_only_right": c, "p": round(mcnemar(b, c), 5)}

    def calibration(rows):
        bins = [(0, 0.5), (0.5, 0.8), (0.8, 0.95), (0.95, 1.01)]
        return {f"{lo}-{min(hi, 1)}": wilson(sum(r["A"][:1] == [r["true"]] for r in rs), len(rs))
                for lo, hi in bins for rs in [[r for r in rows if r["A_p"] is not None and lo <= r["A_p"] < hi]]}

    def top1(rows, arm):
        return sum(r[arm][:1] == [r["true"]] for r in rows) / len(rows)

    decisions = {f"A beats {b}": (top1(custom, "A") - top1(custom, b)) >= 0.05 and paired[f"A vs {b}"]["p"] < 0.05
                 for b in ("B1", "B2")}
    cal_custom = calibration(custom)
    decisions["threshold can be proposed"] = any(v and v[3] >= 30 and v[0] >= 0.95 for v in cal_custom.values())
    print(json.dumps({"history_rows": len(history), "test_accounts": len(results), "customised": len(custom),
                      "novel": sum(r["novel"] for r in results), "rates": table, "paired_customised": paired,
                      "calibration_customised": cal_custom, "calibration_all": calibration(results),
                      "decisions": decisions,
                      "failures_customised": [r for r in custom if r["A"][:1] != [r["true"]]
                                              or r["B1"][:1] != [r["true"]] or r["B2"][:1] != [r["true"]]]},
                     indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()

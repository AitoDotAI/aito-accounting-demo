"""Measure the merged intercompany hybrid on the demo fixture, on a throwaway local engine.

Pre-registered in docs/notes/ic-hybrid-fixture-preregistration.md (#124)
before this script was written. Runs the app's own path per group, as
src/cfo_group.build_ic_view does, with `match_unreferenced` imported, not
copied, and scores each proposal against the generator's `true_reference`.

The engine must be on loopback (the script refuses any other URL), and only
`ic_pairs` is loaded:

    uv run python data/generate_books.py && uv run python data/generate_groups.py
    docker run -d --rm --name aito-ic-measure -p 127.0.0.1:19852:9005 \\
        -e AITO_DISABLE_AUTH=true ghcr.io/aitohq/aito:v2.14.0
    uv run python scripts/measure_ic_hybrid_fixture.py
    docker stop <the container id>

With `--shared-services` it runs the second pre-registration
(docs/notes/ic-hybrid-rule-errors-preregistration.md): the fixture from
`data/generate_groups.py --shared-services`, on the seven groups fixed
there. `--counts-only` checks the stop rule and exits without an engine.

Internal, synthetic data only.
"""

import json
import math
import os
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.aito_v2_client import AitoV2Client  # noqa: E402
from src.ic_matching import AUTO_MATCH_P, match_unreferenced  # noqa: E402

ENGINE = os.environ.get("AITO_LOCAL_URL", "http://127.0.0.1:19852")
DATA = Path(__file__).resolve().parent.parent / "data"
BOOKS = DATA / "books"
# The stop rule: these are the counts #97 reported. Any difference stops the run.
EXPECTED = {"purchases": 2376, "unreferenced": 704, "ic_pairs": 3907}
# The second pre-registration: a seeded random draw of groups, the longest
# prefix of a shuffled list that fits the free image's 10,000 rows.
RULE_ERRORS_SEED = 20261223
ROW_CAP = 10_000
# The draw amendment (2026-12-23, before any scoring): GRP-Itä, GRP-Niemi,
# GRP-Lumi, GRP-Kotka, GRP-Vantaa, GRP-Aalto.
RULE_ERRORS_EXPECTED = {"purchases": 2184, "unreferenced": 673, "ic_pairs": 9490}
MIN_WRONG_PROPOSALS = 10


def draw_groups(groups: list[dict], pair_counts: dict[str, int]) -> list[str]:
    """The pre-registered draw: shuffle the sorted ids with the seed, keep the prefix that fits."""
    import random
    ids = sorted(g["group_id"] for g in groups)
    random.Random(RULE_ERRORS_SEED).shuffle(ids)
    drawn, total = [], 0
    for gid in ids:
        if total + pair_counts[gid] > ROW_CAP:
            break
        drawn.append(gid)
        total += pair_counts[gid]
    return drawn
# As src/books_schema.py on #99, created as a collection the way #99 loads it.
IC_PAIRS_COLUMNS = {"amount_diff": {"type": "String"}, "lag": {"type": "String"},
                    "same_kind": {"type": "String"}, "name_overlap": {"type": "String"},
                    "is_match": {"type": "Boolean"}}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (round(centre - half, 4), round(centre + half, 4))


def refuse_non_loopback(url: str) -> None:
    if urlparse(url).hostname not in ("127.0.0.1", "localhost", "::1"):
        sys.exit(f"refusing a non-loopback engine: {url}")


def wait_for(url: str, seconds: int = 120) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            urllib.request.urlopen(f"{url}/api/v2/schema", timeout=5)
            return
        except OSError:
            time.sleep(2)
    sys.exit(f"no engine answered at {url} within {seconds} s")


def load(name: str) -> list[dict]:
    return json.load(open(BOOKS / f"{name}.json"))


def main(argv: list[str]) -> int:
    rule_errors = "--shared-services" in argv
    groups, sales, purchases, pairs = (load(n) for n in ("groups", "intercompany_sales",
                                                         "intercompany_purchases", "ic_pairs"))
    names = {c["customer_id"]: c["name"] for c in json.load(open(DATA / "customers.json"))}
    expected = EXPECTED
    if rule_errors:
        from data.groups_model import ic_pairs_table
        pair_counts = {g["group_id"]: len(ic_pairs_table(
            [s for s in sales if s["group_id"] == g["group_id"]],
            [p for p in purchases if p["group_id"] == g["group_id"]], names)) for g in groups}
        drawn = draw_groups(groups, pair_counts)
        print(f"drawn (seed {RULE_ERRORS_SEED}): {drawn}", file=sys.stderr)
        print(f"pairs per group, drawn: {sorted(pair_counts[g] for g in drawn)}; "
              f"all 16: {sorted(pair_counts.values())}", file=sys.stderr)
        groups = [g for g in groups if g["group_id"] in drawn]
        sales = [s for s in sales if s["group_id"] in drawn]
        purchases = [p for p in purchases if p["group_id"] in drawn]
        # The app's training table, built from the drawn groups' own referenced lines.
        pairs = ic_pairs_table(sales, purchases, names)
        expected = RULE_ERRORS_EXPECTED
    counts = {"purchases": len(purchases), "unreferenced": sum(1 for p in purchases if not p["ic_reference"]),
              "ic_pairs": len(pairs)}
    if expected is None:
        sys.exit(f"STOP: no expected counts registered yet; the draw gives {counts}. "
                 "Record them as a dated amendment before scoring.")
    if counts != expected:
        sys.exit(f"STOP: counts {counts} differ from the pre-registered {expected}; amend before scoring")
    if "--counts-only" in argv:
        print(f"counts match the pre-registration: {counts}")
        return 0

    refuse_non_loopback(ENGINE)
    wait_for(ENGINE)
    client = AitoV2Client(ENGINE, api_key="local-auth-disabled")
    client.create_collection("ic_pairs", IC_PAIRS_COLUMNS)
    client.insert_batch("ic_pairs", [{k: r[k] for k in IC_PAIRS_COLUMNS} for r in pairs])
    client.optimize("ic_pairs")

    truth = {p["purchase_id"]: p["true_reference"] for p in purchases}
    results = []
    for g in groups:
        g_sales = [s for s in sales if s["group_id"] == g["group_id"]]
        g_purchases = [p for p in purchases if p["group_id"] == g["group_id"]]
        # build_ic_view's steps 1-3: a seller line is open until a referenced purchase claims it.
        claimed = {p["ic_reference"] for p in g_purchases if p.get("ic_reference")}
        open_sales = [s for s in g_sales if s["ic_reference"] not in claimed]
        unreferenced = [p for p in g_purchases if not p.get("ic_reference")]
        results += match_unreferenced(client, unreferenced, open_sales, names)

    n = len(results)
    for r in results:
        r["right"] = r["proposed"] is not None and r["proposed"] == truth[r["purchase_id"]]
    auto = [r for r in results if r["decision"] == "auto"]
    auto_right = sum(r["right"] for r in auto)
    rule_right = sum(r["right"] for r in results)
    wrong_proposals = [r for r in results if r["proposed"] is not None and not r["right"]]
    let_through = [r for r in wrong_proposals if r["decision"] == "auto"]
    low = wilson(auto_right, len(auto))[0]
    report = {
        "engine": ENGINE, "gate": AUTO_MATCH_P, "unreferenced": n,
        "auto": {"lines": len(auto), "rate": round(len(auto) / n, 4), "wilson95": wilson(len(auto), n)},
        "auto_precision": {"right": auto_right, "of": len(auto),
                           "rate": round(auto_right / len(auto), 4) if auto else None,
                           "wilson95": wilson(auto_right, len(auto))},
        "rule_top1": {"right": rule_right, "of": n, "rate": round(rule_right / n, 4), "wilson95": wilson(rule_right, n)},
        "wrong_proposals": {"total": len(wrong_proposals), "held_back": len(wrong_proposals) - len(let_through),
                            "let_through": len(let_through)},
        "let_through": [{k: r[k] for k in ("purchase_id", "amount", "booked", "description", "proposed", "p", "reason")}
                        | {"true": truth[r["purchase_id"]]} for r in let_through],
        "person_queue": {"lines": n - len(auto),
                         "by_reason": dict(Counter(r["reason"] for r in results if r["decision"] == "person"))},
        "reading": ("safe on the demo's data" if not let_through or low >= 0.95
                    else "NOT safe: the gate let wrong pairs through (listed); wording back to Antti"),
    }
    if rule_errors:
        held = len(wrong_proposals) - len(let_through)
        held_low = wilson(held, len(wrong_proposals))[0]
        report["held_back_share"] = {"held": held, "of": len(wrong_proposals),
                                     "wilson95": wilson(held, len(wrong_proposals))}
        report["reading_held_back"] = (
            "inconclusive: fewer than 10 wrong proposals" if len(wrong_proposals) < MIN_WRONG_PROPOSALS
            else "the gate holds back the rule's errors on this fixture" if not let_through or held_low >= 0.90
            else "NOT shown: the gate let wrong proposals through (listed); wording back to Antti")
    print(json.dumps(report, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

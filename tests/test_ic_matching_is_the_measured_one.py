"""The app's intercompany matcher is the one that was measured.

docs/notes/ic-matching-result-2.md measured a rule and pair features in
scripts/probe_ic_matching_*.py. The app reimplements them in
src/ic_matching.py; on the probe's own data, both must pick the same sale
and compute the same features for every test purchase, or the measured
91% at 100% precision does not describe what the app does.
"""

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import probe_ic_matching_features as measured_features  # noqa: E402
import probe_ic_matching_hard as measured  # noqa: E402

from src import ic_matching  # noqa: E402


def as_app_sale(s):
    # The probe calls the seller's date `issued`; the app's lines call it `booked`.
    return {"ic_reference": s["ic_sale_id"], "seller": s["seller"], "buyer": s["buyer"],
            "amount": s["amount"], "booked": s["issued"], "kind": s["kind"], "description": s["description"]}


def test_same_proposal_and_same_features_for_every_test_purchase():
    sales, purchases = measured.generate()
    history = [p for p in purchases if p["booked_month"] < measured.TEST_FROM]
    linked = {p["true_sale"] for p in history}
    test = [p for p in purchases if p["booked_month"] >= measured.TEST_FROM]
    for p in test:
        booked = date.fromisoformat(p["booked"])
        candidates = [s for s in sales if s["buyer"] == p["buyer"] and s["ic_sale_id"] not in linked
                      and booked - timedelta(days=60) <= date.fromisoformat(s["issued"]) <= booked]
        expected = measured.rule_ranking(p, candidates)[0]
        got = ic_matching.rule_ranking(p, [as_app_sale(s) for s in candidates], measured.NAMES)[0]
        assert got["ic_reference"] == expected, p["purchase_id"]
        sale = next(s for s in candidates if s["ic_sale_id"] == expected)
        assert ic_matching.pair_features(p, as_app_sale(sale), measured.NAMES) == \
            measured_features.pair_features(p, sale), p["purchase_id"]

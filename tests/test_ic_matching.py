"""Pairing intercompany lines that carry no shared reference (ADR 0036, result 2).

The rule proposes the seller's line; Aito's `_predict is_match` on the pair's
features says how sure it is; at 0.80 or above the pair is matched
automatically, otherwise it goes to a person with the reason. This is the
pre-registered arm 3 (docs/notes/ic-matching-result-2.md), moved into the app.
"""

from src.ic_matching import (
    AUTO_MATCH_P,
    buyer_kind,
    match_unreferenced,
    pair_features,
)


def sale(sale_id, amount, issued, kind="fee", seller="P", buyer="S1", text="Konsernipalvelut 03/2026"):
    return {"ic_reference": sale_id, "seller": seller, "buyer": buyer, "amount": amount, "booked": issued,
            "kind": kind, "description": text}


def purchase(pid, amount, booked, text, buyer="S1"):
    return {"purchase_id": pid, "buyer": buyer, "amount": amount, "booked": booked, "description": text,
            "ic_reference": None}


NAMES = {"P": "Tähti Group Oy", "S1": "Tähti Chemicals Oyj"}


class ScoringClient:
    """Answers `_predict is_match` from a table of feature combinations to p(true)."""

    def __init__(self, p_by_amount_diff):
        self.p = p_by_amount_diff
        self.queries = []

    def query(self, body):
        self.queries.append(body)
        p = self.p[body["where"]["amount_diff"]]
        return {"hits": [{"$value": True, "$p": p}, {"$value": False, "$p": 1 - p}]}


def test_the_kind_is_read_from_the_clerks_text_as_word_stems():
    assert buyer_kind("TÄHTI GROUP OY konsernipalvelumaksu maaliskuu") == "fee"
    assert buyer_kind("IT support mar") == "IT-tuki"
    assert buyer_kind("THTI GROUP OY insurnce mar") == "unknown"


def test_the_pair_features_are_the_registered_bands():
    f = pair_features(purchase("PUR-1", 1000.0, "2026-03-20", "Tähti Grp konsernipalvelut 3/26"),
                      sale("SALE-1", 1000.0, "2026-03-15"), NAMES)

    assert f == {"amount_diff": "exact", "lag": "4-10", "same_kind": "yes", "name_overlap": "1"}


def test_a_confident_pair_is_matched_automatically():
    client = ScoringClient({"exact": 0.92, "le1": 0.5, "le5": 0.2, "more": 0.02})
    result = match_unreferenced(client, [purchase("PUR-1", 1000.0, "2026-03-20", "konsernipalvelut 3/26")],
                                [sale("SALE-1", 1000.0, "2026-03-15"), sale("SALE-2", 640.0, "2026-03-15")],
                                NAMES)

    assert result[0]["proposed"] == "SALE-1"
    assert result[0]["decision"] == "auto" and result[0]["p"] == 0.92


def test_an_unsure_pair_goes_to_a_person_with_the_reason():
    client = ScoringClient({"exact": 0.92, "le1": 0.5, "le5": 0.2, "more": 0.02})
    result = match_unreferenced(client, [purchase("PUR-1", 960.0, "2026-04-02", "konsernipalvelut 3/26")],
                                [sale("SALE-1", 1000.0, "2026-03-29")], NAMES)

    assert result[0]["decision"] == "person"
    assert result[0]["reason"] == "amount and timing"


def test_a_purchase_with_no_candidate_goes_to_a_person():
    result = match_unreferenced(ScoringClient({}), [purchase("PUR-1", 10.0, "2026-03-20", "x")], [], NAMES)

    assert result[0] == {"purchase_id": "PUR-1", "buyer": "S1", "amount": 10.0, "booked": "2026-03-20",
                         "description": "x", "proposed": None, "p": None, "decision": "person",
                         "reason": "no open intercompany sale to this buyer in the last 60 days"}


def test_the_gate_is_the_pre_registered_threshold():
    assert AUTO_MATCH_P == 0.80


def test_each_feature_combination_is_asked_once():
    client = ScoringClient({"exact": 0.92, "le1": 0.5, "le5": 0.2, "more": 0.02})
    purchases = [purchase(f"PUR-{i}", 1000.0, "2026-03-20", "konsernipalvelut 3/26") for i in range(5)]
    match_unreferenced(client, purchases, [sale("SALE-1", 1000.0, "2026-03-15")], NAMES)

    assert len(client.queries) == 1


# ── One sale, one purchase ──────────────────────────────────────────

SURE = {"exact": 0.92, "le1": 0.5, "le5": 0.2, "more": 0.02}


def test_two_purchases_cannot_both_take_one_sale():
    result = match_unreferenced(ScoringClient(SURE),
                                [purchase("PUR-1", 1000.0, "2026-03-20", "konsernipalvelut 3/26"),
                                 purchase("PUR-2", 1000.0, "2026-03-22", "konsernipalvelut 3/26")],
                                [sale("SALE-1", 1000.0, "2026-03-15")], NAMES)

    by_id = {r["purchase_id"]: r for r in result}
    assert [r["decision"] for r in result].count("auto") == 1
    loser = by_id["PUR-2"]
    assert loser["decision"] == "person" and loser["reason"] == "sale already matched"


def test_a_sale_matched_in_one_month_is_not_matched_again_the_next():
    # Matching runs over every unreferenced purchase, not month by month.
    result = match_unreferenced(ScoringClient(SURE),
                                [purchase("PUR-FEB", 1000.0, "2026-02-25", "konsernipalvelut 2/26"),
                                 purchase("PUR-MAR", 1000.0, "2026-03-05", "konsernipalvelut 2/26")],
                                [sale("SALE-1", 1000.0, "2026-02-20")], NAMES)

    decided = {r["purchase_id"]: (r["decision"], r["reason"]) for r in result}
    assert decided["PUR-FEB"][0] == "auto"
    assert decided["PUR-MAR"] == ("person", "sale already matched")


def test_the_two_halves_of_a_split_lot_do_not_both_claim_the_lot():
    lot = sale("SALE-9", 10_000.0, "2026-03-10", kind="goods", seller="S1", buyer="S3",
               text="Tavaraerä, tilaus 48213")
    halves = [purchase("PUR-A", 6_000.0, "2026-03-15", "tavara til 48213", buyer="S3"),
              purchase("PUR-B", 4_000.0, "2026-03-15", "tavara til 48213", buyer="S3")]

    result = match_unreferenced(ScoringClient({"exact": 0.9, "le1": 0.9, "le5": 0.9, "more": 0.9}), halves, [lot],
                                {**NAMES, "S3": "Tähti Retail Oy"})

    assert sorted(r["decision"] for r in result) == ["auto", "person"]

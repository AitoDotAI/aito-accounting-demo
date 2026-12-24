"""Tests for the payment matching service.

Tests verify invoice matching via _predict invoice_id (link traversal),
amount proximity scoring, and the matching pipeline.
"""

import pytest
import httpx

from src.aito_client import AitoClient
from src.config import Config
from src.matching_service import (
    _amount_match_score,
    _build_explanation,
    explain_match,
    match_bank_txn_to_invoice,
    MatchPair,
)

TEST_CONFIG = Config(
    aito_api_url="https://test.aito.app/db/demo",
    aito_api_key="test-key",
)


class TestAmountMatchScore:
    def test_exact_amount(self):
        assert _amount_match_score(890.50, 890.50) == 1.0

    def test_within_half_percent(self):
        score = _amount_match_score(7850.00, 7852.00)
        assert score >= 0.90

    def test_within_two_percent(self):
        score = _amount_match_score(3100.00, 3099.00)
        assert score >= 0.80

    def test_large_difference_returns_zero(self):
        score = _amount_match_score(890.50, 4220.00)
        assert score == 0.0

    def test_zero_invoice_amount(self):
        assert _amount_match_score(0, 100) == 0.0


class TestMatchBankTxnToInvoice:
    def _mock_predict_invoice(self, httpx_mock, invoice_id, vendor, amount, p=0.10):
        """Mock _predict invoice_id returning invoice rows via link."""
        httpx_mock.add_response(
            url="https://test.aito.app/db/demo/api/v1/_predict",
            json={"offset": 0, "total": 1, "hits": [
                {"$p": p, "invoice_id": invoice_id, "vendor": vendor,
                 "amount": amount, "$why": {"type": "product", "factors": []}},
            ]},
        )

    def test_direct_invoice_match(self, httpx_mock):
        """Aito returns an open invoice directly → matched."""
        self._mock_predict_invoice(httpx_mock, "INV-001", "Telia Finland", 890.50, 0.10)

        client = AitoClient(TEST_CONFIG)
        pair = match_bank_txn_to_invoice(
            client,
            {"txn_id": "TXN-001", "description": "TELIA FINLAND OY", "amount": 890.50, "bank": "OP"},
            [{"invoice_id": "INV-001", "vendor": "Telia Finland", "amount": 890.50}],
        )

        assert pair is not None
        assert pair.invoice_id == "INV-001"
        assert pair.status == "matched"

    def test_vendor_match_different_invoice(self, httpx_mock):
        """Aito returns right vendor but different invoice → matches by vendor + amount."""
        self._mock_predict_invoice(httpx_mock, "INV-999", "SOK Corporation", 10000, 0.13)

        client = AitoClient(TEST_CONFIG)
        pair = match_bank_txn_to_invoice(
            client,
            {"txn_id": "TXN-003", "description": "SOK CORPORATION", "amount": 7852.00, "bank": "Nordea"},
            [{"invoice_id": "INV-003", "vendor": "SOK Corporation", "amount": 7850.00}],
        )

        assert pair is not None
        assert pair.invoice_id == "INV-003"

    def test_no_matching_vendor_returns_none(self, httpx_mock):
        """Aito returns vendors not in open invoices → no match."""
        self._mock_predict_invoice(httpx_mock, "INV-999", "SAP SE", 5000, 0.05)

        client = AitoClient(TEST_CONFIG)
        pair = match_bank_txn_to_invoice(
            client,
            {"txn_id": "TXN-006", "description": "UNKNOWN TRANSFER", "amount": 550.00, "bank": "OP"},
            [{"invoice_id": "INV-004", "vendor": "Unknown Vendor GmbH", "amount": 3100.00}],
        )

        assert pair is None

    def test_aito_error_returns_none(self, httpx_mock):
        """If Aito fails, return None."""
        # Client retries once on connection error before giving up
        for _ in range(2):
            httpx_mock.add_exception(
                httpx.ConnectError("Connection refused"),
                url="https://test.aito.app/db/demo/api/v1/_predict",
            )

        client = AitoClient(TEST_CONFIG)
        pair = match_bank_txn_to_invoice(
            client,
            {"txn_id": "TXN-001", "description": "TELIA", "amount": 890.50, "bank": "OP"},
            [{"invoice_id": "INV-001", "vendor": "Telia Finland", "amount": 890.50}],
        )

        assert pair is None

    def test_empty_open_invoices_returns_none(self, httpx_mock):
        self._mock_predict_invoice(httpx_mock, "INV-999", "Telia Finland", 890.50, 0.10)

        client = AitoClient(TEST_CONFIG)
        pair = match_bank_txn_to_invoice(
            client,
            {"txn_id": "TXN-001", "description": "TELIA", "amount": 890.50, "bank": "OP"},
            [],
        )

        assert pair is None


class TestMatchPair:
    def test_to_dict_includes_all_fields(self):
        pair = MatchPair(
            invoice_id="INV-001",
            invoice_vendor="Telia Finland",
            invoice_amount=890.50,
            bank_txn_id="TXN-001",
            bank_description="TELIA FINLAND OY",
            bank_amount=890.50,
            bank_name="OP Bank",
            confidence=0.95,
            status="matched",
        )
        d = pair.to_dict()

        assert d["invoice_id"] == "INV-001"
        assert d["bank_txn_id"] == "TXN-001"
        assert d["confidence"] == 0.95
        assert d["status"] == "matched"
        assert "explanation" in d


# ── Regressions from the 2026-09-04 live demo (ADR 0018) ────────────
#
# All three returned a 200 with a plausible-looking panel, so only an
# assertion on the CONTENT of the explanation catches them.


class FakePredictClient:
    """Returns a canned `_predict` response without any HTTP.

    Keeps the request body so a test can assert what was asked of Aito,
    not only what was done with the answer.
    """

    def __init__(self, hits):
        self._hits = hits
        self.last_body: dict | None = None

    def _request(self, method, path, json=None, timeout=120.0):
        self.last_body = json
        return {"hits": self._hits}


def _why_for(invoice_id: str, lift: float = 8.0) -> dict:
    """A $why tree shaped like the one Aito returns for a predicted link."""
    return {
        "type": "product",
        "factors": [
            {"type": "baseP", "value": 7.8e-06,
             "proposition": {"invoice_id": {"$has": invoice_id}}},
            {"type": "relatedPropositionLift", "value": lift,
             "proposition": {"description": {"$has": "ACME"}}},
        ],
    }


_TXN = {
    "txn_id": "CUST-0000-TXN-000001",
    "description": "ACME OY VIITE 12345",
    "amount": 1000.0,
    "bank": "Nordea",
    "customer_id": "CUST-0000",
}


class TestExplanationBelongsToTheMatchedInvoice:
    """The defect that reached a live demo: another invoice's explanation.

    When Aito ranks an invoice that is not in the open ledger, the matcher
    substitutes a same-vendor invoice whose amount fits. It used to keep
    Aito's `$why` from the invoice it ranked, so the panel showed a base
    rate for an id that appeared nowhere on screen and labelled the
    payment's own description as counter-evidence.

    The invariant is unchanged; the entry point moved. Since
    td-20260909115133919692 the ranking carries no explanation at all and
    `explain_match` fetches one for the row the user expands, so these
    assert there. Left against `match_bank_txn_to_invoice` they would have
    passed on an empty list -- an assertion that cannot fail.
    """

    def test_direct_match_keeps_aitos_explanation(self):
        client = FakePredictClient([
            {"invoice_id": "INV-1", "vendor": "ACME Oy", "amount": 1000.0,
             "$p": 0.9, "$why": _why_for("INV-1")},
        ])
        ledger = [{"invoice_id": "INV-1", "vendor": "ACME Oy", "amount": 1000.0}]
        pair = match_bank_txn_to_invoice(client, _TXN, ledger)

        assert pair.invoice_id == "INV-1"
        factors = explain_match(client, _TXN, ledger, pair.invoice_id,
                                pair.ranked_invoice_id, pair.model_p)
        base = next(f for f in factors if f["type"] == "base")
        assert base["target_value"] == "INV-1", "explanation must describe the matched invoice"

    def test_substituted_match_does_not_borrow_the_other_invoices_why(self):
        # Aito ranks INV-9 (absent from the ledger); we pair INV-2, same
        # vendor, whose amount fits the payment.
        client = FakePredictClient([
            {"invoice_id": "INV-9", "vendor": "ACME Oy", "amount": 250.0,
             "$p": 0.4, "$why": _why_for("INV-9")},
        ])
        ledger = [{"invoice_id": "INV-2", "vendor": "ACME Oy", "amount": 1000.0}]
        pair = match_bank_txn_to_invoice(client, _TXN, ledger)

        assert pair.invoice_id == "INV-2"
        factors = explain_match(client, _TXN, ledger, pair.invoice_id,
                                pair.ranked_invoice_id, pair.model_p)
        targets = [f.get("target_value") for f in factors if f["type"] == "base"]
        assert "INV-9" not in targets, \
            "the substituted match must not present INV-9's explanation as its own"

    def test_substituted_match_says_it_was_substituted(self):
        client = FakePredictClient([
            {"invoice_id": "INV-9", "vendor": "ACME Oy", "amount": 250.0,
             "$p": 0.4, "$why": _why_for("INV-9")},
        ])
        ledger = [{"invoice_id": "INV-2", "vendor": "ACME Oy", "amount": 1000.0}]
        pair = match_bank_txn_to_invoice(client, _TXN, ledger)

        factors = explain_match(client, _TXN, ledger, pair.invoice_id,
                                pair.ranked_invoice_id, pair.model_p)
        rendered = " ".join(
            p["value"] for f in factors for p in f.get("propositions", []))
        assert "INV-9" in rendered and "same vendor" in rendered, \
            "the panel should say the pairing came from the vendor, naming what Aito ranked"


class TestBaseRateSurvivesExtraction:
    def test_a_tiny_base_rate_is_not_flattened_to_zero(self):
        """A link-target base rate is ~1/128000 and was rounded to 0.0.

        That is what made the popup read "0% x 0.7 = 58%": the factor
        chain started from a literal zero.
        """
        explanation = _build_explanation(
            _TXN, {"invoice_id": "INV-1", "vendor": "ACME Oy", "amount": 1000.0},
            0.9, _why_for("INV-1"))
        base = next(f for f in explanation if f["type"] == "base")
        assert base["base_p"] > 0


class TestCandidateDomainIsTheOpenLedger:
    """The matcher must ask Aito to rank the OPEN invoices, not all of them.

    Without this the candidate domain is every invoice the tenant has ever
    had -- about 2000 -- and the ~30 that are actually outstanding compete
    against 1970 rows that were never eligible. The true invoice loses that
    race whenever the payment quotes no reference number: measured on
    CUST-0007, accuracy on no-reference payments was 11/19 unscoped and
    18/19 scoped, while payments that did quote a reference stayed at 21/21.

    The clause uses the linked key `invoice_id.invoice_id`. `$or` on the
    bare predict target ranks correctly too, but returns `invoice_id: null`
    on every hit after the first, and the matcher reads that field.
    """

    def test_open_invoice_ids_are_sent_as_the_candidate_domain(self):
        client = FakePredictClient([
            {"invoice_id": "CUST-0000-INV-000001", "vendor": "Acme Oy",
             "amount": 1000.0, "$p": 0.48, "$why": _why_for("CUST-0000-INV-000001")},
        ])
        open_invoices = [
            {"invoice_id": "CUST-0000-INV-000001", "vendor": "Acme Oy", "amount": 1000.0},
            {"invoice_id": "CUST-0000-INV-000002", "vendor": "Beta Oy", "amount": 500.0},
        ]

        match_bank_txn_to_invoice(client, _TXN, open_invoices)

        where = client.last_body["where"]
        assert where["invoice_id.invoice_id"] == {
            "$or": ["CUST-0000-INV-000001", "CUST-0000-INV-000002"]
        }

    def test_limit_covers_every_open_invoice(self):
        """A fixed cut is what truncated the true invoice out of the ranking."""
        client = FakePredictClient([])
        open_invoices = [
            {"invoice_id": f"CUST-0000-INV-{i:06d}", "vendor": "Acme Oy", "amount": 100.0}
            for i in range(37)
        ]

        match_bank_txn_to_invoice(client, _TXN, open_invoices)

        assert client.last_body["limit"] == 37

    def test_no_open_invoices_sends_no_domain_clause(self):
        """An empty `$or` would filter every candidate away, not all of them."""
        client = FakePredictClient([])

        match_bank_txn_to_invoice(client, _TXN, [])

        assert "invoice_id.invoice_id" not in client.last_body["where"]


def _open(invoice_id: str, vendor: str, amount: float) -> dict:
    return {"invoice_id": invoice_id, "vendor": vendor, "amount": amount}


def _hit(invoice_id: str, vendor: str, p: float) -> dict:
    return {"invoice_id": invoice_id, "vendor": vendor, "amount": 0.0, "$p": p}


class TestHowConfidentAMatchMustBe:
    """A payment's status comes from one combined score: 0.30 matches, 0.15 suggests.

    For a direct hit the score is half Aito's `$p` and half the amount fit
    (1.0 exact, 0.95 within 0.5%, 0.80 within 2%, 0.50 within 5%, else 0).
    Below 0.15 the payment is left for a person, with no guess shown. These
    tests pin where the lines fall, so a change to them is deliberate.
    """

    INVOICE = _open("CUST-0000-INV-000001", "Acme Oy", 1000.0)

    def status_for(self, p: float, bank_amount: float):
        client = FakePredictClient([_hit(self.INVOICE["invoice_id"], "Acme Oy", p)])
        pair = match_bank_txn_to_invoice(client, {**_TXN, "amount": bank_amount}, [self.INVOICE])
        return pair.status if pair else None

    def test_an_exact_amount_is_matched_whatever_aito_says(self):
        # 0.5 from the amount alone clears the 0.30 line.
        assert self.status_for(p=0.0, bank_amount=1000.0) == "matched"

    def test_an_amount_4_percent_off_is_matched_only_with_some_support_from_aito(self):
        assert self.status_for(p=0.12, bank_amount=1040.0) == "matched"      # 0.06 + 0.25
        assert self.status_for(p=0.08, bank_amount=1040.0) == "suggested"    # 0.04 + 0.25

    def test_an_amount_over_5_percent_off_rests_on_aito_alone(self):
        assert self.status_for(p=0.32, bank_amount=1100.0) == "suggested"    # 0.16
        assert self.status_for(p=0.28, bank_amount=1100.0) is None           # 0.14: a person decides
        assert self.status_for(p=0.62, bank_amount=1100.0) == "matched"      # 0.31


class TestADirectHitIsNeverOverruledByASubstitute:
    """The Pukaron/Kardex defect: an invoice Aito ranked first lost to arithmetic."""

    def test_the_open_invoice_aito_ranked_wins_over_a_better_scoring_substitute(self):
        ranked = _open("CUST-0000-INV-000001", "Acme Oy", 1040.0)       # 4% off
        substitute = _open("CUST-0000-INV-000002", "Kardex Oy", 1000.0)  # exact
        client = FakePredictClient([
            _hit(ranked["invoice_id"], "Acme Oy", 0.001),
            # Aito also ranked a closed Kardex invoice; its open one fits the amount exactly.
            _hit("CUST-0000-INV-000099", "Kardex Oy", 0.001),
        ])

        pair = match_bank_txn_to_invoice(client, _TXN, [ranked, substitute])

        # The substitute would score 0.6004, the direct hit 0.2505.
        assert pair.invoice_id == ranked["invoice_id"]
        assert pair.status == "suggested" and pair.ranked_invoice_id is None

    def test_a_substitute_is_used_only_when_aito_ranked_no_open_invoice(self):
        substitute = _open("CUST-0000-INV-000002", "Kardex Oy", 1000.0)
        client = FakePredictClient([_hit("CUST-0000-INV-000099", "Kardex Oy", 0.001)])

        pair = match_bank_txn_to_invoice(client, _TXN, [substitute])

        assert pair.invoice_id == substitute["invoice_id"]
        assert pair.ranked_invoice_id == "CUST-0000-INV-000099"


class TestTheRankingIsBoundToTheTenantsInvoices:
    """`customer_id` in `where` is evidence; only the filter on the linked row bounds the candidates."""

    def test_a_tenants_payment_filters_the_linked_invoice_by_tenant(self):
        client = FakePredictClient([])

        match_bank_txn_to_invoice(client, _TXN, [_open("CUST-0000-INV-000001", "Acme Oy", 1000.0)])

        where = client.last_body["where"]
        assert where["invoice_id.customer_id"] == _TXN["customer_id"]
        assert where["customer_id"] == _TXN["customer_id"]

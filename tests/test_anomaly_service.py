"""Tests for the anomaly detection service.

Tests verify inverse prediction scoring, severity classification,
and human-readable anomaly descriptions.
"""

import pytest
import httpx

from src.aito_client import AitoClient
from src.config import Config
from src.anomaly_service import (
    AnomalyFlag,
    classify_severity,
    scan_invoice,
)

TEST_CONFIG = Config(
    aito_api_url="https://test.aito.app/db/demo",
    aito_api_key="test-key",
)


def _mock_predict(httpx_mock, feature, p):
    httpx_mock.add_response(
        json={"offset": 0, "total": 1, "hits": [
            {"$p": p, "feature": feature, "$why": {"type": "product"}},
        ]},
    )


class TestClassifySeverity:
    def test_high(self):
        assert classify_severity(0.80) == "high"
        assert classify_severity(0.95) == "high"

    def test_medium(self):
        assert classify_severity(0.60) == "medium"
        assert classify_severity(0.79) == "medium"

    def test_low(self):
        assert classify_severity(0.15) == "low"
        assert classify_severity(0.59) == "low"


class TestScanInvoice:
    def test_normal_invoice_returns_none(self, httpx_mock):
        """High-confidence predictions mean no anomaly."""
        _mock_predict(httpx_mock, "4400", 0.91)   # gl_code
        _mock_predict(httpx_mock, "Sanna L.", 0.93)  # approver

        client = AitoClient(TEST_CONFIG)
        result = scan_invoice(client, {
            "invoice_id": "INV-001",
            "vendor": "Kesko Oyj",
            "amount": 4220.00,
            "category": "supplies",
        })

        assert result is None  # Not anomalous

    def test_unknown_vendor_flags_as_anomaly(self, httpx_mock):
        """Low confidence on all fields = unfamiliar pattern."""
        _mock_predict(httpx_mock, "6100", 0.29)   # gl_code
        _mock_predict(httpx_mock, "Mikael H.", 0.25)  # approver

        client = AitoClient(TEST_CONFIG)
        result = scan_invoice(client, {
            "invoice_id": "INV-002",
            "vendor": "Brand New Corp",
            "amount": 45000.00,
        })

        assert result is not None
        assert result.anomaly_score > 0.60
        assert result.severity in ("high", "medium")
        assert "Brand New Corp" in result.title

    def test_gl_mismatch_flags_anomaly(self, httpx_mock):
        """When stated GL differs from predicted GL = mismatch anomaly."""
        _mock_predict(httpx_mock, "4400", 0.91)   # gl predicts 4400
        _mock_predict(httpx_mock, "Sanna L.", 0.88)  # approver

        client = AitoClient(TEST_CONFIG)
        result = scan_invoice(client, {
            "invoice_id": "INV-003",
            "vendor": "Kesko Oyj",
            "amount": 4220.00,
            "gl_code": "5100",  # stated GL differs from predicted
        })

        # The comment that used to stand here argued this would NOT flag,
        # because 1 - max(0.91, 0.88) = 0.09 is under the 0.15 threshold --
        # and asserted nothing, so it never noticed that scan_invoice
        # overrides the score for exactly this case. A confident prediction
        # contradicted by the stated GL is the anomaly; the score comes from
        # gl_p * 0.8, not from 1 - max_p.
        assert result is not None
        assert result.category == "gl_mismatch"
        assert result.anomaly_score == pytest.approx(0.91 * 0.8)
        assert result.anomaly_score > 0.15, \
            "1 - max_p would be 0.09 here and the mismatch would go unreported"
        assert "5100" in result.title and "4400" in result.title

    def test_moderate_confidence_flags_as_low(self, httpx_mock):
        """Moderate confidence should flag as low severity."""
        _mock_predict(httpx_mock, "4100", 0.60)   # gl_code
        _mock_predict(httpx_mock, "Sanna L.", 0.55)  # approver

        client = AitoClient(TEST_CONFIG)
        result = scan_invoice(client, {
            "invoice_id": "INV-004",
            "vendor": "Fazer Bakeries",
            "amount": 22400.00,
        })

        assert result is not None
        assert result.anomaly_score > 0.30
        assert result.severity in ("low", "medium")

    def test_aito_error_returns_none(self, httpx_mock):
        """If Aito fails, don't flag — we can't assess."""
        # Client retries once on connection error before giving up
        for _ in range(2):
            httpx_mock.add_exception(httpx.ConnectError("refused"))

        client = AitoClient(TEST_CONFIG)
        result = scan_invoice(client, {
            "invoice_id": "INV-005",
            "vendor": "Kesko Oyj",
            "amount": 4220.00,
        })

        assert result is None


class TestAnomalyFlag:
    def test_to_dict(self):
        flag = AnomalyFlag(
            invoice_id="INV-001",
            vendor="Brand New Corp",
            amount=45000.00,
            title="Unfamiliar pattern — Brand New Corp",
            description="Low confidence all fields",
            recommendation="Verify vendor identity",
            category="unfamiliar",
            anomaly_score=0.71,
            severity="medium",
        )
        d = flag.to_dict()

        assert d["invoice_id"] == "INV-001"
        assert d["anomaly_score"] == 0.71
        assert d["severity"] == "medium"


def _mock_search(httpx_mock, rows):
    httpx_mock.add_response(
        json={"offset": 0, "total": len(rows), "hits": rows},
    )


class TestTheGlMismatchSentenceSaysOnlyTrueThings:
    """The explanation a controller reads must not dress $p as a row count.

    `gl_p` is a `$p` off a `_predict` hit: a smoothed posterior over a
    candidate domain that spans the whole instance, with `customer_id`
    supplying evidence rather than a filter (docs/notes/
    matching-confidence-is-not-aitos.md). "87 of 100 historical invoices"
    is therefore two untrue claims in one sentence — that the number is a
    count, and that the population is this customer's.

    Either say the real count, scoped to the customer, or say the
    probability and call it one.
    """

    @pytest.fixture(autouse=True)
    def _forget_the_roster(self):
        """The employee roster is cached process-wide, so the second test in
        this class would skip its `employees` request and consume the next
        registered response as the invoice history instead."""
        from src import employee_directory
        employee_directory._cache.clear()
        yield
        employee_directory._cache.clear()

    def _scan(self, httpx_mock, invoice, history):
        _mock_predict(httpx_mock, "4400", 0.91)      # gl_code
        _mock_predict(httpx_mock, "Sanna L.", 0.88)  # approver
        _mock_search(httpx_mock, [{"employee_id": "E-1", "name": "Sanna L."}])
        if history is not None:
            _mock_search(httpx_mock, history)
        return scan_invoice(AitoClient(TEST_CONFIG), invoice)

    INVOICE = {
        "invoice_id": "INV-003",
        "customer_id": "CUST-0000",
        "vendor": "Kesko Oyj",
        "amount": 4220.00,
        "gl_code": "5100",     # stated GL differs from the predicted 4400
    }

    def test_the_mismatch_is_flagged_at_all(self, httpx_mock):
        """Guards the branch the rest of this class asserts on."""
        result = self._scan(httpx_mock, self.INVOICE, [])
        assert result is not None
        assert result.category == "gl_mismatch"

    def test_a_count_claim_is_the_customers_own_count(self, httpx_mock):
        """9 of this customer's 12 Kesko invoices use 4400 — so say that."""
        history = ([{"gl_code": "4400"}] * 9) + ([{"gl_code": "5100"}] * 3)
        result = self._scan(httpx_mock, self.INVOICE, history)

        assert "9 of 12" in result.description
        assert "this customer's" in result.description
        # 91, from gl_p 0.91, is the number that must not appear as a count.
        assert "91 of 100" not in result.description

    def test_without_history_it_states_a_probability_as_a_probability(self, httpx_mock):
        """A vendor new to the customer has no count to report."""
        result = self._scan(httpx_mock, self.INVOICE, [])

        assert "of 100" not in result.description
        assert "p=0.91" in result.description

    def test_a_predicted_gl_the_customer_never_used_is_not_hidden(self, httpx_mock):
        """0 of 12 is the interesting case, not one to round away."""
        result = self._scan(httpx_mock, self.INVOICE, [{"gl_code": "5100"}] * 12)

        assert "none" in result.description.lower()
        assert "12" in result.description
        assert "p=0.91" in result.description


class TestTheCountIsCompleteOrItIsNotQuoted:
    """A partial sample is not a count, and an error is not an empty history.

    Two holes the CPO review found in the fix above
    (2026-10-31). `vendor_gl_history` asked for 50 rows and summed what
    came back, so a vendor with 237 invoices produced "N of 50" -- a
    denominator that is the page size, not the customer's history. And it
    answered `{}` for a failed query, a missing customer and a genuinely
    new vendor alike, which rendered the "this customer has no prior
    invoices from X" sentence over an error. The same class of untrue
    sentence the fix was for, one level down.
    """

    @pytest.fixture(autouse=True)
    def _forget_the_roster(self):
        from src import employee_directory
        employee_directory._cache.clear()
        yield
        employee_directory._cache.clear()

    INVOICE = {
        "invoice_id": "INV-003",
        "customer_id": "CUST-0000",
        "vendor": "Kesko Oyj",
        "amount": 4220.00,
        "gl_code": "5100",
    }

    def _scan(self, httpx_mock, history_response):
        _mock_predict(httpx_mock, "4400", 0.91)
        _mock_predict(httpx_mock, "Sanna L.", 0.88)
        _mock_search(httpx_mock, [{"employee_id": "E-1", "name": "Sanna L."}])
        history_response(httpx_mock)
        return scan_invoice(AitoClient(TEST_CONFIG), dict(self.INVOICE))

    def test_a_truncated_sample_is_not_quoted_as_a_count(self, httpx_mock):
        """50 rows back out of 237 says nothing about the other 187."""
        def truncated(mock):
            mock.add_response(json={
                "offset": 0, "total": 237,
                "hits": [{"gl_code": "4400"}] * 30 + [{"gl_code": "5100"}] * 20,
            })
        result = self._scan(httpx_mock, truncated)

        assert "of 50" not in result.description, \
            "50 is the page size, not the number of invoices this customer has"
        assert "30 of" not in result.description
        assert "p=0.91" in result.description

    def test_a_complete_sample_is_quoted_as_a_count(self, httpx_mock):
        def complete(mock):
            mock.add_response(json={
                "offset": 0, "total": 12,
                "hits": [{"gl_code": "4400"}] * 9 + [{"gl_code": "5100"}] * 3,
            })
        result = self._scan(httpx_mock, complete)
        assert "9 of 12" in result.description

    def test_a_failed_history_query_does_not_claim_an_empty_history(self, httpx_mock):
        def failing(mock):
            # The client retries once, as test_aito_error_returns_none shows.
            for _ in range(2):
                mock.add_response(status_code=500, json={"error": "boom"})
        result = self._scan(httpx_mock, failing)

        assert "no prior invoices" not in result.description, \
            "the query failed; whether the customer has history is unknown"
        assert "p=0.91" in result.description

    def test_counting_without_a_customer_is_a_programming_error(self):
        """Every invoice has a customer_id; counting without one would
        count across all 255 tenants, which is the leak this service
        guards against elsewhere. scan_invoice tolerates an invoice with
        no customer (it is the documented input) and simply does not ask
        for a count -- but a direct caller gets told."""
        from src.anomaly_service import vendor_gl_history
        with pytest.raises(ValueError, match="customer_id"):
            vendor_gl_history(AitoClient(TEST_CONFIG), "", "Kesko Oyj")

    def test_an_invoice_with_no_customer_quotes_no_count(self, httpx_mock):
        _mock_predict(httpx_mock, "4400", 0.91)
        _mock_predict(httpx_mock, "Sanna L.", 0.88)
        invoice = {k: v for k, v in self.INVOICE.items() if k != "customer_id"}
        result = scan_invoice(AitoClient(TEST_CONFIG), invoice)
        assert "no prior invoices" not in result.description
        assert "p=0.91" in result.description


class TestAFlagCarriesTheEvidenceBehindIt:
    """A flagged line shows why Aito expected something else (ADR 0033, step 4).

    The GL prediction's $why is what made the stated account look wrong, so
    it travels with the flag instead of being dropped after scoring.
    """

    WHY = {"type": "product", "factors": [
        {"type": "baseP", "value": 0.3, "proposition": {"gl_code": {"$has": "4400"}}},
        {"type": "relatedPropositionLift", "value": 3.0, "proposition": {"vendor": {"$has": "Kesko Oyj"}}},
    ]}

    def scan(self, httpx_mock, customer_id):
        # A tenant id per test: the staff directory is cached per tenant.
        httpx_mock.add_response(json={"offset": 0, "total": 1, "hits": [
            {"$p": 0.91, "feature": "4400", "$why": self.WHY}]})
        _mock_predict(httpx_mock, "Sanna L.", 0.88)
        _mock_search(httpx_mock, [])  # the tenant's staff, to name the approver
        _mock_search(httpx_mock, [])  # the vendor's GL history for the sentence
        return scan_invoice(AitoClient(TEST_CONFIG), {
            "invoice_id": "INV-003", "customer_id": customer_id, "vendor": "Kesko Oyj",
            "amount": 4220.00, "gl_code": "5100"})

    def test_the_flag_carries_the_gl_predictions_why(self, httpx_mock):
        flag = self.scan(httpx_mock, "CUST-9105")

        assert any(f.get("type") == "pattern" and f.get("lift") == 3.0 for f in flag.why)

    def test_the_why_comes_with_the_value_and_probability_it_explains(self, httpx_mock):
        flag = self.scan(httpx_mock, "CUST-9107").to_dict(with_why=True)

        assert (flag["why_value"], flag["why_p"]) == ("4400", 0.91)

    def test_the_why_is_in_the_flags_dict(self, httpx_mock):
        assert self.scan(httpx_mock, "CUST-9106").to_dict(with_why=True)["why"]

    def test_the_why_is_left_out_unless_asked_for(self, httpx_mock):
        # /api/anomalies/scan and its precomputed payloads have no override
        # join, so they must not carry a $why that a correction has outdated.
        flag = self.scan(httpx_mock, "CUST-9108").to_dict()

        assert "why" not in flag and "why_value" not in flag and "why_p" not in flag

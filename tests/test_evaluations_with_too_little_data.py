"""A tenant with too little data gets a row that says so, not a 500.

On a 32-invoice tenant one `_evaluate` came back with metrics Aito could
not compute (null), and `round(None)` turned the whole Quality →
Evaluations page into a 500 (found by the cold-timing run, 24.12). The
other tasks had answered. The row that could not be measured now says why,
through the same `error` field the page already renders, and the rest of
the table is shown.
"""

from src.aito_client import AitoError
from src.quality_service import compute_evaluations_matrix

MEASURED = {"accuracy": 0.8, "baseAccuracy": 0.5, "accuracyGain": 0.3,
            "testSamples": 30, "geomMeanP": 0.41, "meanRank": 1.2}


class FakeEvaluate:
    """Answers each task's `_evaluate` by the table it evaluates."""

    def __init__(self, by_table: dict):
        self.by_table = by_table

    def evaluate(self, body):
        answer = self.by_table[body["evaluate"]["from"]]
        if isinstance(answer, Exception):
            raise answer
        return answer


def rows(by_table):
    return {r["task"]: r for r in compute_evaluations_matrix(FakeEvaluate(by_table), "CUST-0063")["evaluations"]}


def test_a_task_whose_metrics_aito_could_not_compute_says_so_and_the_page_still_renders():
    unmeasured = {"accuracy": None, "baseAccuracy": None, "accuracyGain": None,
                  "testSamples": 0, "geomMeanP": None, "meanRank": None}

    result = rows({"invoices": MEASURED, "bank_transactions": unmeasured, "help_impressions": MEASURED})

    assert "too little data" in result["Bank-txn match"]["error"]
    assert result["Bank-txn match"]["testSamples"] == 0
    assert "error" not in result["GL code"] and result["GL code"]["accuracy"] == 80.0


def test_one_missing_metric_is_named_rather_than_shown_as_zero():
    partly = {**MEASURED, "geomMeanP": None}

    result = rows({"invoices": MEASURED, "bank_transactions": partly, "help_impressions": MEASURED})

    assert "geomMeanP" in result["Bank-txn match"]["error"]


def test_an_empty_test_selection_is_still_reported_as_an_error_row():
    empty = AitoError("Aito returned 400 for POST /_evaluate: the test selection matched no rows in 10000 rows")

    result = rows({"invoices": MEASURED, "bank_transactions": MEASURED, "help_impressions": empty})

    assert result["Help click"]["error"]
    assert result["GL code"]["accuracy"] == 80.0


def test_a_metric_the_response_leaves_out_is_shown_as_before():
    # A response without `meanRank` (an older API shape) is not an error.
    without = {k: v for k, v in MEASURED.items() if k != "meanRank"}

    result = rows({"invoices": without, "bank_transactions": MEASURED, "help_impressions": MEASURED})

    assert "error" not in result["GL code"] and result["GL code"]["meanRank"] == 0


def test_a_task_with_too_little_data_is_flagged_so_the_page_can_show_it_as_information():
    unmeasured = {**MEASURED, "geomMeanP": None}
    failed = AitoError("Aito returned 503 for POST /_evaluate")

    result = rows({"invoices": MEASURED, "bank_transactions": unmeasured, "help_impressions": failed})

    assert result["Bank-txn match"]["too_little_data"] is True
    assert "too_little_data" not in result["Help click"]   # a failure stays an error
    assert "too_little_data" not in result["GL code"]

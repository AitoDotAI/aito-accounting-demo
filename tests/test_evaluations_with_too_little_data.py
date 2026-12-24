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
    """Answers each task's `_evaluate` by the table it evaluates.

    `test_rows` gives how many test rows a table holds for the tenant (30
    unless stated); `evaluated` records the tables `_evaluate` was run on.
    """

    def __init__(self, by_table: dict, test_rows: dict | None = None):
        self.by_table = by_table
        self.test_rows = test_rows or {}
        self.evaluated = []

    def search(self, table, where, limit=10):
        return {"offset": 0, "total": self.test_rows.get(table, 30), "hits": []}

    def evaluate(self, body):
        self.evaluated.append(body["evaluate"]["from"])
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


def test_a_task_with_no_test_rows_is_too_little_data_and_evaluate_is_not_run():
    # The 32-invoice tenant had no help impressions: `_evaluate` answered 400
    # "the test selection matched no rows", the row showed red, and the page
    # was never cached because an Aito call had failed (dry run, 24.12).
    client = FakeEvaluate({"invoices": MEASURED, "bank_transactions": MEASURED,
                           "help_impressions": MEASURED}, test_rows={"help_impressions": 0})

    result = {r["task"]: r for r in compute_evaluations_matrix(client, "CUST-0063")["evaluations"]}

    assert result["Help click"]["too_little_data"] is True
    assert "no test rows" in result["Help click"]["error"]
    assert "help_impressions" not in client.evaluated
    assert "too_little_data" not in result["GL code"]


def test_a_400_for_another_reason_stays_an_error():
    failed = AitoError("Aito returned 400 for POST /_evaluate: unknown field 'page'")

    result = rows({"invoices": MEASURED, "bank_transactions": MEASURED, "help_impressions": failed})

    assert result["Help click"]["error"] and "too_little_data" not in result["Help click"]


def test_the_count_asks_exactly_what_the_test_selection_asks():
    # The count stands in for `_evaluate`'s testSource. It mirrors `from` and
    # `where`; a `limit` only caps a non-empty selection. Anything else in a
    # testSource (a sample, an offset) could make the count > 0 while the
    # selection is empty, so a new key must fail here until the count mirrors it.
    counted, sources = [], []

    class Recorder(FakeEvaluate):
        def search(self, table, where, limit=10):
            counted.append((table, where))
            return super().search(table, where, limit)

        def evaluate(self, body):
            sources.append(body["testSource"])
            return super().evaluate(body)

    compute_evaluations_matrix(Recorder({"invoices": MEASURED, "bank_transactions": MEASURED,
                                         "help_impressions": MEASURED}), "CUST-0063")

    assert all(set(s) <= {"from", "where", "limit"} and s.get("limit", 1) > 0 for s in sources), sources
    assert sorted(counted, key=str) == sorted(((s["from"], s["where"]) for s in sources), key=str)

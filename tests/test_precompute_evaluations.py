"""Quality → Evaluations is served from the precompute, like the other heavy pages.

It was the one heavy page with no precompute: every visit after the
10-minute cache expired ran four `_evaluate` calls live, 8.5 s cold on a
fresh engine (measured 24.12). It is now precomputed for the same tenants
as the other `_evaluate` view (`prediction_accuracy`): not lite, and not
skipped. For every other tenant nothing is written and the page computes
live, as before.
"""

import importlib.util
import os
from pathlib import Path

os.environ.setdefault("AITO_SKIP_STARTUP_WARMUP", "1")
os.environ.setdefault("CACHE_WATCH_SECONDS", "0")

import pytest                                              # noqa: E402

from src import app as app_module                           # noqa: E402
from src import cache                                       # noqa: E402
from src.aito_client import AitoError                       # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "precompute_predictions",
    Path(__file__).resolve().parent.parent / "data" / "precompute_predictions.py")
pp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pp)

TENANT = "CUST-0001"
TABLE = {"evaluations": [{"task": "GL code", "accuracy": 80.0}]}


@pytest.fixture
def recorded(monkeypatch):
    written: dict[str, object] = {}
    monkeypatch.setattr(pp, "save", lambda cid, name, data: written.__setitem__(name, data) or 0)
    monkeypatch.setattr(pp, "routing_rules", lambda *a, **k: [])
    for fn in ("precompute_invoices_pending", "precompute_matching", "precompute_anomalies",
               "precompute_quality_overview", "precompute_rules", "precompute_prediction_accuracy",
               "precompute_rule_performance_for_customer"):
        monkeypatch.setattr(pp, fn, lambda *a, **k: {"stub": True})
    monkeypatch.setattr(pp, "compute_evaluations_matrix", lambda client, customer_id: TABLE)
    return written


def test_the_evaluations_are_precomputed_where_evaluate_runs(recorded):
    pp.precompute_one_customer(None, TENANT, [], lite=False, skip_evaluate=False)

    assert recorded[pp.EVALUATIONS] == TABLE


@pytest.mark.parametrize("lite,skip", [(False, True), (True, False)])
def test_nothing_is_written_where_evaluate_is_skipped_so_the_page_stays_live(recorded, lite, skip):
    # An empty stub here would show a tenant an empty table where today it
    # gets a live one.
    pp.precompute_one_customer(None, TENANT, [], lite=lite, skip_evaluate=skip)

    assert pp.EVALUATIONS not in recorded


def test_a_table_computed_while_aito_failed_is_not_precomputed(recorded, monkeypatch):
    # A precompute is served for days; a transient error row must not be.
    from src.aito_failures import record_failure

    def failing(client, customer_id):
        record_failure("POST /_evaluate: 503")
        return {"evaluations": [{"task": "GL code", "error": "Aito returned 503"}]}

    monkeypatch.setattr(pp, "compute_evaluations_matrix", failing)

    pp.precompute_one_customer(None, TENANT, [], lite=False, skip_evaluate=False)

    assert pp.EVALUATIONS not in recorded


class NoEvaluate:
    def evaluate(self, body):
        raise AssertionError("the page ran _evaluate although a precompute was stored")


def test_the_page_serves_the_precompute_without_running_evaluate(monkeypatch):
    cache._l1.clear()
    monkeypatch.setattr(cache, "_aito", None)
    monkeypatch.setattr(app_module, "v2_client", NoEvaluate())
    monkeypatch.setattr(app_module.precomputed, "load",
                        lambda cid, name: TABLE if name == "quality_evaluations_scoped" else None)

    assert app_module.quality_evaluations(customer_id=TENANT) == TABLE


def test_without_a_precompute_the_page_computes_live_as_before(monkeypatch):
    cache._l1.clear()
    monkeypatch.setattr(cache, "_aito", None)
    monkeypatch.setattr(app_module.precomputed, "load", lambda cid, name: None)
    import src.quality_service as quality_service
    monkeypatch.setattr(quality_service, "compute_evaluations_matrix", lambda client, customer_id: TABLE)

    assert app_module.quality_evaluations(customer_id=TENANT) == TABLE


@pytest.mark.parametrize("stored", [{"evaluations": []}, {"version": 0, "evaluations": []}])
def test_a_precompute_of_another_version_is_refused_and_the_page_computes_live(monkeypatch, stored):
    from src import precompute_store, precomputed
    from src.quality_service import EVALUATIONS_VERSION

    monkeypatch.setattr(precompute_store, "get", lambda key: stored)
    assert precomputed.load(TENANT, "quality_evaluations_scoped") is None

    current = {"version": EVALUATIONS_VERSION, "evaluations": []}
    monkeypatch.setattr(precompute_store, "get", lambda key: current)
    assert precomputed.load(TENANT, "quality_evaluations_scoped") == current


def test_the_live_table_carries_its_version():
    from src.quality_service import EVALUATIONS_VERSION, compute_evaluations_matrix

    class Answers:
        def search(self, table, where, limit=10):
            return {"total": 10, "hits": []}

        def evaluate(self, body):
            return {"accuracy": 0.5, "baseAccuracy": 0.4, "accuracyGain": 0.1,
                    "testSamples": 10, "geomMeanP": 0.3, "meanRank": 1.1}

    assert compute_evaluations_matrix(Answers(), TENANT)["version"] == EVALUATIONS_VERSION

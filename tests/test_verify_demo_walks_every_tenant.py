"""The demo dry run walks every page for every tenant, and a 500 on any of them fails it.

A fresh-engine run on 24.12 found two pages answering 500 on one tenant
only (rules on both, evaluations on the 32-invoice one). The old dry run
walked one tenant and neither page, so it passed. These tests run the
walk against a stubbed server.
"""

import importlib.util
import sys
from pathlib import Path

import httpx

_spec = importlib.util.spec_from_file_location(
    "verify_demo", Path(__file__).resolve().parent.parent / "scripts" / "verify_demo.py")
vd = importlib.util.module_from_spec(_spec)
sys.modules["verify_demo"] = vd   # its dataclasses resolve their module by name
_spec.loader.exec_module(vd)

HEADLINE, SMALL = "CUST-0001", "CUST-0063"

GOOD = {
    "/api/health": {"status": "ok", "aito_connected": True},
    "/api/customers": {"customers": [{"customer_id": HEADLINE}, {"customer_id": SMALL}]},
    "/api/invoices/pending": {"invoices": [{"gl_code": "4600", "confidence": 0.9}]},
    "/api/nav/badges": {"invoices": 1, "matching": 0, "anomalies": 0},
    "/api/formfill/templates": {"templates": [{"vendor": "Acme Oy"}]},
    "/api/rules/candidates": {"candidates": [{"support_total": 5}]},
    "/api/matching/pairs": {"pairs": [{"status": "matched", "matched_by": "aito"}] * 6},
    "/api/anomalies/scan": {"metrics": {"scanned": 10}, "flags": []},
    "/api/quality/overview": {"automation": {"total": 4, "rule": 1, "aito": 1, "human": 1, "none": 1,
                                             "rule_pct": 25, "aito_pct": 25, "human_pct": 25,
                                             "automation_rate": 50}},
    "/api/quality/predictions": {"overall_accuracy": 90, "base_accuracy": 50, "total_evaluated": 10,
                                 "confidence_table": [1], "accuracy_by_type": [1]},
    "/api/quality/evaluations": {"evaluations": [{"task": "GL code", "accuracy": 80.0}]},
    "/api/help/search": {"articles": [{"customer_id": "*"}]},
    "/api/cfo/report": {"month": "2025-12", "months_available": ["2025-12"], "spend": {"spend": 1}},
    "/api/multitenancy/landing": {"sections": 3},
}


def stub(overrides=None):
    asked = []

    def handler(request: httpx.Request):
        cid = request.url.params.get("customer_id")
        asked.append((request.url.path, cid))
        answer = (overrides or {}).get((request.url.path, cid), GOOD[request.url.path])
        if isinstance(answer, int):
            return httpx.Response(answer, json={"detail": "boom"})
        return httpx.Response(200, json=answer)

    return httpx.Client(base_url="http://app", transport=httpx.MockTransport(handler)), asked


def statuses(outcomes):
    return {(o.step, o.customer): o.status for o in outcomes}


def test_every_tenant_scoped_page_is_asked_for_every_tenant():
    http, asked = stub()

    vd.walk(http, (HEADLINE, SMALL))

    for path in ("/api/rules/candidates", "/api/quality/evaluations", "/api/cfo/report"):
        assert (path, HEADLINE) in asked and (path, SMALL) in asked, path


def test_a_500_on_the_small_tenant_only_fails_the_run():
    http, _ = stub({("/api/quality/evaluations", SMALL): 500})

    result = statuses(vd.walk(http, (HEADLINE, SMALL)))

    assert result[("quality/evaluations", SMALL)] == "FAIL"
    assert result[("quality/evaluations", HEADLINE)] == "ok"


def test_a_200_that_carries_an_error_fails():
    http, _ = stub({("/api/cfo/report", SMALL): {"error": "Aito returned 503"}})

    assert statuses(vd.walk(http, (HEADLINE, SMALL)))[("cfo/report", SMALL)] == "FAIL"


def test_a_sparse_answer_is_thin_on_a_small_tenant_and_a_failure_on_the_headline():
    empty = {"candidates": []}
    http, _ = stub({("/api/rules/candidates", SMALL): empty, ("/api/rules/candidates", HEADLINE): empty})

    result = statuses(vd.walk(http, (HEADLINE, SMALL)))

    assert result[("rules/candidates", SMALL)] == "THIN"
    assert result[("rules/candidates", HEADLINE)] == "FAIL"


def test_an_evaluation_that_failed_in_aito_fails_but_too_little_data_does_not():
    failed = {"evaluations": [{"task": "GL code", "accuracy": 80.0},
                              {"task": "Help click", "error": "Aito returned 503"}]}
    small = {"evaluations": [{"task": "GL code", "accuracy": 80.0},
                             {"task": "Bank-txn match", "error": "too little data", "too_little_data": True}]}
    http, _ = stub({("/api/quality/evaluations", HEADLINE): failed, ("/api/quality/evaluations", SMALL): small})

    result = statuses(vd.walk(http, (HEADLINE, SMALL)))

    assert result[("quality/evaluations", HEADLINE)] == "FAIL"
    assert result[("quality/evaluations", SMALL)] == "ok"


def test_every_step_asks_for_its_own_connection():
    # On the v2.14.2 dry run (24.12) the step after a 500 failed with
    # "connection reset": it reused a keep-alive connection the server had
    # dropped, and never reached the server. One step's failure must not
    # become the next one's.
    headers = []

    def handler(request: httpx.Request):
        headers.append(request.headers.get("connection"))
        return httpx.Response(200, json=GOOD[request.url.path])

    http = httpx.Client(base_url="http://app", transport=httpx.MockTransport(handler))

    vd.walk(http, (HEADLINE, SMALL))

    assert headers and set(headers) == {"close"}

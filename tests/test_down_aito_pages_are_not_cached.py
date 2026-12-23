"""A page computed while Aito failed is served, but never stored (td-20261105161953190031).

#74 stopped the matching page from caching an Aito outage as "no
payments". The sibling pages have the same shape: their services catch
`AitoError` and return an all-zero answer, and the endpoint stored that
in L1 and in the shared table, so one blip showed every visitor, on every
container, "no anomalies", "no rules" or "0% automation" until it expired.

Every Aito call that fails now records itself for the request
(src/aito_failures.py), and a page computed with any failure is not
stored. The visitor who hit the failure gets the same answer as before;
turning it into an error is Antti's call.
"""

import os
import threading
from concurrent.futures import ThreadPoolExecutor

os.environ.setdefault("AITO_SKIP_STARTUP_WARMUP", "1")
os.environ.setdefault("CACHE_WATCH_SECONDS", "0")

import pytest                                              # noqa: E402

from src import app as app_module                           # noqa: E402
from src import cache                                       # noqa: E402
from src.aito_client import AitoClient, AitoError           # noqa: E402
from src.aito_failures import in_this_context, record_failure, watching_aito   # noqa: E402
from src.aito_v2_client import AitoV2Client                 # noqa: E402
from src.config import Config                               # noqa: E402

TENANT = "CUST-0001"


class DownClient(AitoV2Client):
    """The app's own client, with Aito refusing every connection."""

    def __init__(self):
        super().__init__("http://127.0.0.1:9", api_key="unused")

    def _send(self, method, path, json=None, timeout=None):
        raise AitoError(f"Aito request failed: {method} {path}: Connection refused")


class RecordingAito:
    """Stands in for the shared cache table and records what is written to it."""

    def __init__(self):
        self.written_keys = []

    def _request(self, method, path, json=None, **kwargs):
        if json and "key" in json:
            self.written_keys.append(json["key"])
        return {}

    def search(self, *args, **kwargs):
        return {"hits": []}


@pytest.fixture
def down(monkeypatch):
    monkeypatch.setattr(app_module.precomputed, "load", lambda cid, name: None)
    monkeypatch.setattr(app_module, "v2_client", DownClient())
    shared = RecordingAito()
    monkeypatch.setattr(cache, "_aito", shared)
    cache._l1.clear()
    yield shared
    cache._l1.clear()


PAGES = [
    ("anomalies", lambda: app_module.anomalies_scan(customer_id=TENANT)),
    ("rules", lambda: app_module.rules_candidates(customer_id=TENANT)),
    ("quality", lambda: app_module.quality_overview(customer_id=TENANT)),
    ("evaluations:scoped", lambda: app_module.quality_evaluations(customer_id=TENANT)),
    ("predictions", lambda: app_module.quality_predictions(customer_id=TENANT)),
    ("help_stats", lambda: app_module.help_stats(customer_id=TENANT)),
]


@pytest.mark.parametrize("name,page", PAGES, ids=[p[0] for p in PAGES])
def test_a_page_computed_while_aito_was_down_is_served_but_stored_nowhere(name, page, down):
    body = page()

    assert body is not None, "the visitor got nothing"
    assert cache.get(app_module.page_cache_key(name, TENANT)) is None, f"L1 stored the {name} page"
    assert down.written_keys == [], f"the shared table stored the {name} page"


def test_the_warmup_stores_no_page_computed_while_aito_was_down(down, monkeypatch):
    monkeypatch.setattr(app_module, "_match_and_cache", lambda cid: None)
    stored = []
    monkeypatch.setattr(cache, "set", lambda key, *a, **k: stored.append(key))

    app_module.warm_tenant(TENANT, deep=True)

    assert stored == []


def test_a_failure_in_a_worker_thread_counts_for_the_request():
    def call(_):
        record_failure("POST /_query: down")

    with watching_aito() as failures:
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(in_this_context(call), range(3)))

    assert len(failures) == 3


def test_without_a_watch_a_failure_is_recorded_nowhere():
    record_failure("POST /_query: down")  # must not raise

    with watching_aito() as failures:
        pass
    assert failures == []


def test_both_clients_record_a_failed_call():
    for client in (AitoClient(Config(aito_api_url="http://127.0.0.1:9", aito_api_key="unused")),
                   AitoV2Client("http://127.0.0.1:9", api_key="unused")):
        with watching_aito() as failures:
            with pytest.raises(AitoError):
                client.search("invoices", {"customer_id": TENANT})
        assert len(failures) == 1, type(client).__name__


def test_a_page_computed_with_no_failure_is_stored(monkeypatch, down):
    # help_stats imports its service at call time, so the module is patched.
    import src.help_service as help_service
    monkeypatch.setattr(help_service, "customer_help_stats", lambda client, cid: {"impressions": 3})

    app_module.help_stats(customer_id=TENANT)

    assert cache.get(app_module.page_cache_key("help_stats", TENANT)) == {"impressions": 3}


def test_concurrent_requests_do_not_see_each_others_failures():
    seen = {}

    def request(name, fail):
        with watching_aito() as failures:
            if fail:
                record_failure("down")
            threading.Event().wait(0.05)
            seen[name] = list(failures)

    threads = [threading.Thread(target=request, args=("a", True)),
               threading.Thread(target=request, args=("b", False))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert seen == {"a": ["down"], "b": []}


class PredictionsDown(DownClient):
    """Search answers; every prediction fails, in the page's worker threads."""

    def _send(self, method, path, json=None, timeout=None):
        if "predict" in (json or {}):
            raise AitoError(f"Aito returned 503 for {method} {path}")
        if (json or {}).get("from") == "invoices":
            return {"offset": 0, "total": 1, "hits": [{
                "invoice_id": f"{TENANT}-INV-000001", "customer_id": TENANT, "vendor": "Telia Finland Oyj",
                "amount": 120.0, "category": "telecom", "description": "phone", "invoice_date": "2026-03-01"}]}
        return {"offset": 0, "total": 0, "hits": []}


def test_the_invoices_page_is_not_stored_when_its_predictions_failed(down, monkeypatch):
    # The landing page: the invoice list loads, the predictions behind it do not.
    monkeypatch.setattr(app_module, "v2_client", PredictionsDown())

    app_module.invoices_pending(customer_id=TENANT)

    key = app_module.page_cache_key("invoices", TENANT)
    assert cache.get(key) is None
    # The routing rules came from searches that answered, so they may be stored.
    assert key not in down.written_keys


class FailsForOneTenant(DownClient):
    """Aito answers tenant B and fails tenant A, holding both requests in flight together."""

    def __init__(self, failing: str, barrier: threading.Barrier):
        super().__init__()
        self.failing, self.barrier = failing, barrier

    def _send(self, method, path, json=None, timeout=None):
        self.barrier.wait(timeout=5)  # both requests are inside Aito calls at once
        if self.failing in str((json or {}).get("where")):
            raise AitoError(f"Aito returned 503 for {method} {path}")
        return {"offset": 0, "total": 7, "hits": []}


def test_overlapping_requests_keep_their_own_failures(down, monkeypatch):
    # FastAPI runs each request in its own context: tenant A's failure must
    # not stop tenant B's page from being stored, nor B's success let A's in.
    from fastapi.testclient import TestClient

    tenant_b = "CUST-0002"
    # help_stats makes two searches per request: each round, both requests meet here.
    monkeypatch.setattr(app_module, "v2_client", FailsForOneTenant(TENANT, threading.Barrier(2)))
    monkeypatch.setattr(app_module, "_load_known_customers", lambda: {TENANT, tenant_b})
    responses = {}

    def visit(cid):
        with TestClient(app_module.app) as http:
            responses[cid] = http.get("/api/help/stats", params={"customer_id": cid}).status_code

    threads = [threading.Thread(target=visit, args=(cid,)) for cid in (TENANT, tenant_b)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)

    assert responses == {TENANT: 200, tenant_b: 200}
    assert cache.get(app_module.page_cache_key("help_stats", TENANT)) is None
    assert cache.get(app_module.page_cache_key("help_stats", tenant_b)) is not None


# ── Form Fill (demo step 3) ─────────────────────────────────────────

class VendorSearchesDown(PredictionsDown):
    """The tenant's sample loads; each vendor's history search fails."""

    def _send(self, method, path, json=None, timeout=None):
        if "vendor" in ((json or {}).get("where") or {}):
            raise AitoError(f"Aito returned 503 for {method} {path}")
        return super()._send(method, path, json=json, timeout=timeout)


def test_form_fill_templates_are_not_stored_when_their_searches_failed(down, monkeypatch):
    monkeypatch.setattr(app_module, "v2_client", VendorSearchesDown())

    app_module.formfill_templates(customer_id=TENANT, limit=6)

    key = app_module.derived_key("formfill_templates", TENANT, 6)
    assert cache.get(key) is None
    assert key not in down.written_keys


def test_form_fill_predictions_are_not_stored_when_they_failed(down, monkeypatch):
    # The fields are predicted in worker threads; their failures must count.
    monkeypatch.setattr(app_module, "v2_client", PredictionsDown())
    monkeypatch.setattr(app_module.public_demo, "ENABLED", False)

    app_module.formfill_predict({"customer_id": TENANT, "vendor": "Telia Finland Oyj"})

    assert not [k for k in cache._l1 if "formfill" in str(k)], "L1 stored the failed predictions"
    assert not [k for k in down.written_keys if "formfill" in k]

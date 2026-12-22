"""A help search in PUBLIC_DEMO mode writes nothing to the shared Aito.

/api/help/search caches its answer under a key built from the raw query
`q`, and the cache's second layer is a table on the shared Aito instance:
every new search was a delete plus an insert there, so anyone could fill
that table by typing. In public mode the answer is cached in this process
only. `limit` is also clamped, so one request cannot ask Aito for an
unbounded number of articles.
"""

import pytest
from fastapi.testclient import TestClient

import src.app as app_module
from src import cache, public_demo

ARTICLE = {"article_id": "ART-1", "title": "Approval policy"}


class SharedAito:
    """Stands in for the Aito behind both the help ranking and the L2 cache."""

    def __init__(self):
        self.writes = []
        self.recommend_limits = []

    def recommend(self, table, where, field, **kw):
        self.recommend_limits.append(kw.get("limit"))
        return {"hits": [ARTICLE] * kw.get("limit", 5)}

    def search(self, table, where, limit=10):
        return {"hits": []}  # an L2 miss

    def _request(self, method, path, json=None, **kw):
        self.writes.append((method, path))
        return {}


@pytest.fixture
def shared(monkeypatch):
    aito = SharedAito()
    monkeypatch.setattr(app_module, "v2_client", aito)
    monkeypatch.setattr(app_module, "_load_known_customers", lambda: {"CUST-0000"})
    monkeypatch.setattr(cache, "_aito", aito)
    monkeypatch.setattr(cache, "_l1", {})
    return aito


@pytest.fixture(params=[True, False], ids=["public", "private"])
def mode(request, monkeypatch):
    monkeypatch.setattr(public_demo, "ENABLED", request.param)
    return request.param


def search(q="how do I approve", limit=5):
    return TestClient(app_module.app).get("/api/help/search", params={
        "customer_id": "CUST-0000", "page": "/invoices", "q": q, "limit": limit})


def test_a_help_search_writes_to_aito_only_outside_public_mode(shared, mode):
    response = search()

    assert response.status_code == 200
    assert response.json()["articles"][0]["article_id"] == "ART-1"
    if mode:
        assert shared.writes == []
    else:
        assert ("POST", "/data/cache_entries") in shared.writes


def test_a_repeated_public_help_search_is_still_served_from_memory(shared, mode):
    search()
    search()

    assert len(shared.recommend_limits) == 1


def test_the_help_search_limit_is_clamped(shared, mode):
    response = search(limit=100000)

    assert response.status_code == 200
    assert shared.recommend_limits == [50]
    assert len(response.json()["articles"]) == 50

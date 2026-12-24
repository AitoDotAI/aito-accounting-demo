"""A cold page reads the shared cache table once per key, not twice.

Each cached page used to check the cache, take the per-key compute lock,
and check the cache again. Both checks read the shared L2 table, so a
cold page paid two Aito round trips per key before computing anything
(measured on a fresh engine, 24.12: 3-4 serial lookups before any work).

The check inside the lock is there for one case: another request in THIS
process computed the page while we waited for the lock. That request
stored it in L1 before releasing the lock, so the second check only needs
L1. A value another container wrote to L2 during the wait is not seen;
this request then computes the same answer again and writes it last,
which is what already happens when two containers miss at once.
"""

import os
import threading

os.environ.setdefault("AITO_SKIP_STARTUP_WARMUP", "1")
os.environ.setdefault("CACHE_WATCH_SECONDS", "0")

import pytest                                              # noqa: E402

from src import app as app_module                           # noqa: E402
from src import cache                                       # noqa: E402

TENANT = "CUST-0001"


class CountingSharedTable:
    """Stands in for the shared cache table; counts reads per key."""

    def __init__(self):
        self.reads: dict[str, int] = {}

    def search(self, table, where, limit=10):
        key = where.get("key")
        self.reads[key] = self.reads.get(key, 0) + 1
        return {"hits": []}

    def _request(self, method, path, json=None, **kwargs):
        return {}


@pytest.fixture
def shared(monkeypatch):
    table = CountingSharedTable()
    monkeypatch.setattr(cache, "_aito", table)
    monkeypatch.setattr(app_module.precomputed, "load", lambda cid, name: None)
    cache._l1.clear()
    yield table
    cache._l1.clear()


def test_a_cold_page_reads_the_shared_table_once_for_its_key(shared, monkeypatch):
    import src.help_service as help_service
    monkeypatch.setattr(help_service, "customer_help_stats", lambda client, cid: {"impressions": 3})
    key = app_module.page_cache_key("eval:probe", TENANT)
    monkeypatch.setattr(app_module, "derived_key", lambda *a: key)
    import src.evaluation_service as evaluation_service
    monkeypatch.setattr(evaluation_service, "run_evaluation", lambda *a, **k: {"kpis": {}})

    app_module.quality_evaluate(customer_id=TENANT, domain="invoices", predict="gl_code",
                                input_fields="vendor", limit=10)

    assert shared.reads[key] == 1


def test_a_request_that_waited_on_the_lock_gets_the_holders_page_without_computing(shared, monkeypatch):
    key = "probe-page"
    computed = []
    holder_inside = threading.Event()
    release = threading.Event()

    def compute():
        computed.append(1)
        holder_inside.set()
        release.wait(5)
        return {"page": "the holder's"}

    def visit(out):
        value = cache.get(key)
        if value is None:
            with cache.compute_lock(key):
                value = cache.get_local(key)
                if value is None:
                    value = compute()
                    cache.set(key, value)
        out.append(value)

    first, second = [], []
    holder = threading.Thread(target=visit, args=(first,))
    holder.start()
    holder_inside.wait(5)
    waiter = threading.Thread(target=visit, args=(second,))
    waiter.start()
    release.set()
    holder.join(5)
    waiter.join(5)

    assert computed == [1]
    assert second == [{"page": "the holder's"}]


def test_a_value_only_in_the_shared_table_is_not_returned_by_the_local_check(shared):
    # The case the docstring states: another container's write during the
    # wait is not seen, and the request recomputes the same answer.
    cache._l1.clear()
    shared.search = lambda table, where, limit=10: {"hits": [{"value": "{}", "created_at": 0, "ttl": 10**12}]}

    assert cache.get_local("any") is None


def test_a_page_computed_and_released_between_our_miss_and_our_lock_is_not_computed_again(shared):
    # The interleaving the second check exists for: we miss, another thread
    # computes, stores and releases, and only then do we take the lock.
    key = "probe-gap"
    computed = []

    assert cache.get(key) is None                     # our miss
    with cache.compute_lock(key):                      # the other thread, start to finish
        computed.append("other")
        cache.set(key, {"page": "other's"})
    with cache.compute_lock(key):                      # now we take the lock
        value = cache.get_local(key)
        if value is None:
            computed.append("ours")
            value = {"page": "ours"}

    assert computed == ["other"] and value == {"page": "other's"}

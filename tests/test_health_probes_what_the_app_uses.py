"""/api/health reports whether the Aito the app answers from is reachable.

In v2 mode every page reads the v2 env, but the probe still ran a v1
`_search` on `customers`. On an engine holding only the v2 env (the end
state of a v2 cutover, and a fresh-engine dry run on 24.12) health said
`aito_connected: false` while every page answered. It now probes the
client the pages use: the v2 one in v2 mode, the v1 one otherwise.
"""

import os

os.environ.setdefault("AITO_SKIP_STARTUP_WARMUP", "1")
os.environ.setdefault("CACHE_WATCH_SECONDS", "0")

from src import app as app_module   # noqa: E402
from src import cache               # noqa: E402


class Probe:
    def __init__(self, reachable: bool):
        self.reachable = reachable

    def check_connectivity(self) -> bool:
        return self.reachable


def test_in_v2_mode_health_reports_the_v2_env(monkeypatch):
    monkeypatch.setattr(cache, "_aito", None)
    cache._l1.clear()
    monkeypatch.setattr(app_module, "aito", Probe(reachable=False))      # no v1 tables
    monkeypatch.setattr(app_module, "v2_client", Probe(reachable=True))  # the env the pages read

    assert app_module.health()["aito_connected"] is True
    cache._l1.clear()


def test_an_unreachable_v2_env_is_reported_even_when_v1_answers(monkeypatch):
    monkeypatch.setattr(cache, "_aito", None)
    cache._l1.clear()
    monkeypatch.setattr(app_module, "aito", Probe(reachable=True))
    monkeypatch.setattr(app_module, "v2_client", Probe(reachable=False))

    assert app_module.health()["aito_connected"] is False
    cache._l1.clear()

"""The shared re-check script keeps the promises Antti approves it on.

scripts/recheck_cfo_shared.py is run once against shared Aito, by Antti.
Before it is, these hold: its client sends nothing but `POST /_query`, the
plan mode opens no connection, it refuses shared's quiet hours, and the
grey band it compares lifts by is the page's own.
"""

import importlib.util
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("recheck_cfo_shared", ROOT / "scripts" / "recheck_cfo_shared.py")
recheck = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recheck)


@pytest.mark.parametrize("method,path", [
    ("PUT", "/schema/invoices"), ("DELETE", "/schema/invoices"), ("POST", "/data/invoices/batch"),
    ("POST", "/data/invoices/optimize"), ("POST", "/_evaluate"), ("GET", "/schema"),
])
def test_the_run_client_refuses_everything_but_a_query(method, path):
    client = recheck.ReadOnlyClient("http://127.0.0.1:9", api_key="unused")

    with pytest.raises(PermissionError, match="read-only"):
        client._request(method, path, json={})
    assert client.sent == []


def test_the_plan_client_answers_without_opening_a_connection(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("the plan opened a connection")
    client = recheck.PlanClient()
    monkeypatch.setattr(client._client, "request", no_network)
    client._tables["invoices"] = [{"customer_id": "CUST-0001", "vendor": "A"}, {"customer_id": "CUST-0002"}]

    read = client.search("invoices", {"customer_id": "CUST-0001"}, limit=10)
    prediction = client.predict("invoices", {"customer_id": "CUST-0001"}, "gl_code")

    assert read["total"] == 1 and prediction["hits"] == []
    assert len(client.sent) == 2


def test_the_run_refuses_shareds_quiet_hours(monkeypatch):
    class NineInHelsinki(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2027, 1, 5, 9, 0, tzinfo=ZoneInfo("Europe/Helsinki"))
    monkeypatch.setattr(recheck, "datetime", NineInHelsinki)

    with pytest.raises(SystemExit, match="quiet window"):
        recheck.run()


def test_the_grey_band_is_the_pages_own():
    page = (ROOT / "frontend" / "lib" / "lift-display.ts").read_text()
    low, high = re.search(r"NEAR_ONE = \{ low: ([\d.]+), high: ([\d.]+) \}", page).groups()

    assert recheck.NEAR_ONE == {"low": float(low), "high": float(high)}


def test_flags_differ_when_shared_flags_another_invoice_or_moves_p_beyond_the_tolerance():
    local = [{"invoice_id": "I-1", "why_value": "4600", "why_p": 0.96, "assistant": "act"}]

    assert recheck.same_flags(local, [{**local[0], "why_p": 0.93}])
    assert not recheck.same_flags(local, [{**local[0], "why_p": 0.90}])
    assert not recheck.same_flags(local, [*local, {**local[0], "invoice_id": "I-2"}])
    assert not recheck.same_flags(local, [{**local[0], "assistant": "propose"}])


def test_the_strongest_pattern_is_read_by_lift_and_named_by_its_fields():
    lines = {"lines": [{"line": {"invoice_id": "I-1"}, "flag": {"why": [
        {"type": "base", "base_p": 0.17},
        {"type": "pattern", "lift": 1.5, "propositions": [{"field": "amount", "value": "1.0"}]},
        {"type": "pattern", "lift": 5.7, "propositions": [{"field": "vendor", "value": "V"},
                                                          {"field": "category", "value": "logistics"}]}]}},
        {"line": {"invoice_id": "I-2"}, "flag": None}]}

    assert recheck.strongest_pattern_fields(lines) == {"I-1": ["category", "vendor"]}

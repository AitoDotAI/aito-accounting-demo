"""The CFO endpoints refuse what they cannot answer, rather than guessing."""

import pytest
from fastapi.testclient import TestClient

import src.app as app_module
from tests.test_cfo_report import TENANT, FakeClient, history


def pin_roster(monkeypatch):
    # The app checks customer_id against data/customers.json when that file
    # exists, so pin the roster: the result must not depend on the checkout.
    monkeypatch.setattr(app_module, "_load_known_customers", lambda: {TENANT})


@pytest.fixture
def client(monkeypatch):
    pin_roster(monkeypatch)
    monkeypatch.setattr(app_module, "v2_client", FakeClient(history()))
    monkeypatch.setattr(app_module, "_cfo_invoices", lambda customer_id: history())
    return TestClient(app_module.app)


def test_a_month_without_invoices_is_a_400_naming_the_months_there_are(client):
    response = client.get("/api/cfo/report", params={"customer_id": TENANT, "month": "2019-01"})

    assert response.status_code == 400
    assert "2024-05..2026-04" in response.json()["detail"]


def test_a_field_that_is_not_a_driver_is_a_400(client):
    response = client.get("/api/cfo/lines", params={"customer_id": TENANT, "month": "2026-03",
                                                    "field": "approver", "key": "x"})

    assert response.status_code == 400


def test_the_report_answers_for_a_month_with_invoices(client):
    body = client.get("/api/cfo/report", params={"customer_id": TENANT, "month": "2026-03"}).json()

    assert body["drivers"]["vendor"]["rows"][0]["key"] == "Uusi Toimittaja Oy"


def test_a_month_that_is_not_yyyy_mm_is_a_400(client):
    response = client.get("/api/cfo/lines", params={"customer_id": TENANT, "month": "March",
                                                    "field": "vendor", "key": "x"})

    assert response.status_code == 400


def test_a_line_corrected_after_it_was_shown_loses_its_why_on_reopen(monkeypatch):
    # The flags may be cached; the override join must not be.
    from src import cache

    class Flag:
        def to_dict(self, with_why=False):
            return {"title": "Unusual GL", "why": ["evidence"] if with_why else None,
                    "why_value": "4400", "why_p": 0.9}

    fake = FakeClient(history())
    overrides = []
    fake.search = (lambda table, where, limit=10: {"hits": list(overrides), "total": len(overrides)}
                   if table == "overrides" else FakeClient.search(fake, table, where, limit))
    pin_roster(monkeypatch)
    monkeypatch.setattr(app_module, "v2_client", fake)
    monkeypatch.setattr(app_module, "_cfo_invoices", lambda customer_id: history())
    monkeypatch.setattr("src.cfo_report.scan_invoice", lambda client, inv: Flag())
    monkeypatch.setattr(cache, "get", lambda key: _store.get(key))
    monkeypatch.setattr(cache, "set", lambda key, value, ttl=0, local_only=False: _store.__setitem__(key, value))
    _store = {}
    http = TestClient(app_module.app)
    params = {"customer_id": TENANT, "month": "2026-03", "field": "vendor", "key": "Uusi Toimittaja Oy"}

    first = http.get("/api/cfo/lines", params=params).json()
    corrected = first["lines"][0]["line"]["invoice_id"]
    assert first["lines"][0]["flag"]["why"] == ["evidence"]

    overrides.append({"invoice_id": corrected})
    again = http.get("/api/cfo/lines", params=params).json()

    line = next(x for x in again["lines"] if x["line"]["invoice_id"] == corrected)
    assert line["overridden"] is True and line["flag"]["why"] == []
    assert corrected not in again["at_stake"]["invoice_ids"]

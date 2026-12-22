"""The CFO endpoints refuse what they cannot answer, rather than guessing."""

import pytest
from fastapi.testclient import TestClient

import src.app as app_module
from tests.test_cfo_report import TENANT, FakeClient, history


@pytest.fixture
def client(monkeypatch):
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

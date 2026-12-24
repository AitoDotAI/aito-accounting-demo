"""In PUBLIC_DEMO mode the API does not describe the Aito behind it.

Three things a stranger could read from the public demo:
  - /api/health returned the Aito instance URL;
  - /api/schema returned the whole Aito schema;
  - an Aito failure came back with its message, which carries the method,
    the path and up to 500 characters of Aito's response body.

In public mode /api/health leaves the URL out, /api/schema is a 404 and an
Aito failure is reported as a generic error. The detail is still printed to
the server log. Off (the default), all three behave as before.
"""

import pytest
from fastapi.testclient import TestClient

import src.app as app_module
from src import public_demo
from src.aito_client import AitoError

client = TestClient(app_module.app)

# What an Aito error message carries: method, path and the response body.
AITO_DETAIL = 'POST /_search: {"message":"internal table cache_entries column key"}'


class FailingAito:
    def search(self, *args, **kwargs):
        raise AitoError(f"Aito returned 400 for {AITO_DETAIL}", status_code=400,
                        body=AITO_DETAIL)

    def get_schema(self, *args, **kwargs):
        return {"schema": {"invoices": {"type": "table", "columns": {"vendor": {}}}}}


@pytest.fixture(params=[True, False], ids=["public", "private"])
def mode(request, monkeypatch):
    monkeypatch.setattr(public_demo, "ENABLED", request.param)
    monkeypatch.setattr(app_module, "v2_client", FailingAito())
    monkeypatch.setattr(app_module, "_load_known_customers", lambda: {"CUST-0000"})
    monkeypatch.setattr(app_module.cache, "get", lambda key: None)
    monkeypatch.setattr(app_module.cache, "set", lambda *a, **k: None)
    return request.param


def test_api_health_names_the_aito_url_only_outside_public_mode(mode, monkeypatch):
    # /api/health probes the client the pages use (v2_client), not the v1 one.
    monkeypatch.setattr(app_module.v2_client, "check_connectivity", lambda: True, raising=False)

    body = client.get("/api/health").json()

    assert ("aito_url" in body) is (not mode)
    assert body["aito_connected"] is True


def test_a_cached_health_entry_from_a_private_process_loses_its_url(mode, monkeypatch):
    # The cache table is shared, so a non-public process may have written it.
    entry = {"status": "ok", "aito_connected": True, "aito_url": "http://aito.invalid"}
    monkeypatch.setattr(app_module.cache, "get", lambda key: entry if key == "health" else None)

    body = client.get("/api/health").json()

    assert ("aito_url" in body) is (not mode)


def test_api_schema_is_a_404_in_public_mode(mode):
    response = client.get("/api/schema")

    if mode:
        assert response.status_code == 404
        assert "invoices" not in response.text
    else:
        assert response.status_code == 200
        assert "invoices" in response.json()["schema"]


@pytest.mark.parametrize("path", [
    "/api/customers",
    "/api/invoices/raw?customer_id=CUST-0000",
    "/api/invoices/by_vendor?customer_id=CUST-0000&vendor=Kesko",
    "/api/formfill/vendors?customer_id=CUST-0000",
])
def test_an_aito_failure_is_reported_without_its_detail_in_public_mode(mode, path, capsys):
    response = client.get(path)

    error = response.json()["error"]
    assert error
    if mode:
        assert AITO_DETAIL not in response.text
        assert "_search" not in response.text
        # ...but the operator still sees it.
        assert AITO_DETAIL in capsys.readouterr().err
    else:
        assert AITO_DETAIL in error

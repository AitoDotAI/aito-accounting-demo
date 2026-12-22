"""A customer_id sent in a JSON body gets the same checks as one in the query.

The roster middleware only reads query parameters, so the POST routes that
take customer_id from the body used to accept anything. Two ways that went
wrong:

  - a JSON object passes `if not customer_id` and lands in the Aito `where`
    as an operator: {"customer_id": {"$not": "x"}} predicts across every
    tenant's invoices;
  - an id the roster does not know was accepted on the body routes while the
    same id on a GET was a 400.

Form Fill field values go into the same `where`, so they must be plain
values too: text, a number or a boolean.
"""

import pytest
from fastapi.testclient import TestClient

import src.app as app_module
from src import cache

client = TestClient(app_module.app)

RULE = {"conditions": [{"field": "vendor", "value": "Kesko Oyj"}],
        "target": {"field": "gl_code", "value": "4000"}}

# Each body route with a body that is valid apart from its customer_id.
BODY_ROUTES = {
    "/api/formfill/predict": {"vendor": "Kesko Oyj"},
    "/api/formfill/submit": {"fields": [{"field": "vendor", "predicted_value": "Kesko Oyj",
                                         "user_value": "Kesko Oyj", "source": "user",
                                         "confidence": 0.9, "accepted": True}]},
    "/api/help/impression": {"article_id": "ART-1", "page": "/invoices", "clicked": False},
    "/api/rules/promote": {"rule": RULE, "support": {"match": 3, "total": 4}},
    "/api/rules/demote": {"rule": RULE},
}


class NoAito:
    """Fails the test if a rejected request still reaches Aito."""

    def __getattr__(self, name):
        raise AssertionError(f"rejected request reached Aito: {name}")


@pytest.fixture
def no_aito(monkeypatch):
    monkeypatch.setattr(app_module, "v2_client", NoAito())
    monkeypatch.setattr(app_module, "predict_fields",
                        lambda client, where: pytest.fail(f"predicted with {where!r}"))
    monkeypatch.setattr(app_module, "_load_known_customers", lambda: {"CUST-0000"})


@pytest.mark.parametrize("path", BODY_ROUTES)
def test_a_json_object_as_customer_id_is_a_400(no_aito, path):
    body = {**BODY_ROUTES[path], "customer_id": {"$not": "CUST-0000"}}

    response = client.post(path, json=body)

    assert response.status_code == 400, response.text


@pytest.mark.parametrize("path", BODY_ROUTES)
def test_an_unknown_body_customer_id_is_a_400_when_the_roster_is_loaded(no_aito, path):
    body = {**BODY_ROUTES[path], "customer_id": "CUST-NOPE"}

    response = client.post(path, json=body)

    assert response.status_code == 400, response.text
    assert "unknown customer_id" in response.text


@pytest.mark.parametrize("value", [{"$not": "x"}, {"$exists": True}, ["a", "b"]])
def test_a_formfill_field_value_that_is_not_a_plain_value_is_a_400(no_aito, value):
    response = client.post("/api/formfill/predict",
                           json={"customer_id": "CUST-0000", "vendor": value})

    assert response.status_code == 400, response.text


def test_formfill_predict_still_takes_text_numbers_and_booleans(monkeypatch):
    seen = []
    monkeypatch.setattr(app_module, "_load_known_customers", lambda: {"CUST-0000"})
    monkeypatch.setattr(app_module, "predict_fields",
                        lambda client, where: seen.append(where) or {"fields": []})
    monkeypatch.setattr(cache, "get", lambda key: None)
    monkeypatch.setattr(cache, "set", lambda *a, **k: None)

    response = client.post("/api/formfill/predict", json={
        "customer_id": "CUST-0000", "vendor": "Kesko Oyj", "amount": 120.5,
        "due_days": 14, "description": None,
    })

    assert response.status_code == 200, response.text
    assert seen == [{"vendor": "Kesko Oyj", "amount": 120.5, "due_days": 14,
                     "customer_id": "CUST-0000"}]

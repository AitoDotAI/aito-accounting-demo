"""The group's intercompany view for a month (ADR 0036): pairs, $p, auto or a person, the reason."""

import pytest

from src.cfo_group import build_ic_view

GID = "GRP-Tähti"
MEMBERS = [{"group_id": GID, "customer_id": "P", "role": "parent"},
           {"group_id": GID, "customer_id": "S1", "role": "subsidiary"}]
SALES = [
    {"ic_reference": "R1", "group_id": GID, "seller": "P", "buyer": "S1", "kind": "fee", "amount": 1000.0,
     "booked": "2026-03-10", "description": "Konsernipalvelut 03/2026"},
    {"ic_reference": "R2", "group_id": GID, "seller": "P", "buyer": "S1", "kind": "fee", "amount": 500.0,
     "booked": "2026-03-12", "description": "Konsernipalvelut 03/2026"},
]
PURCHASES = [
    {"purchase_id": "R1-B", "group_id": GID, "seller": "P", "buyer": "S1", "kind": "fee", "amount": 1000.0,
     "booked": "2026-03-14", "ic_reference": "R1", "description": "TÄHTI GROUP OY KONS.PALV 3/26"},
    {"purchase_id": "R2-B", "group_id": GID, "seller": None, "buyer": "S1", "kind": None, "amount": 500.0,
     "booked": "2026-03-15", "ic_reference": None, "description": "mgmt fee mar"},
]


class Client:
    def __init__(self, tables, p=0.9, total_missing=False):
        self.tables, self.p, self.total_missing = tables, p, total_missing

    def search(self, table, where, limit=10):
        rows = [r for r in self.tables[table] if all(r.get(k) == v for k, v in where.items())]
        return {"hits": rows} if self.total_missing else {"hits": rows, "total": len(rows)}

    def query(self, body):
        assert body["from"] == "ic_pairs" and body["predict"] == "is_match"
        return {"hits": [{"$value": True, "$p": self.p}]}


TABLES = {"ic_group_members": MEMBERS, "intercompany_sales": SALES, "intercompany_purchases": PURCHASES,
          "customers": [{"customer_id": "P", "name": "Tähti Group Oy"}, {"customer_id": "S1", "name": "Tähti Chemicals Oyj"}]}


def test_the_unreferenced_purchase_is_paired_and_matched_automatically_when_aito_is_sure():
    view = build_ic_view(Client(TABLES, p=0.9), GID, "2026-03")

    assert [(m["purchase_id"], m["proposed"], m["decision"]) for m in view["matches"]] == [("R2-B", "R2", "auto")]
    assert view["summary"] == {"auto": {"lines": 1, "euros": 500.0}, "person": {"lines": 0, "euros": 0.0}}
    assert view["eliminated"] == 1500.0 and view["differences"] == []


def test_an_unsure_pair_goes_to_a_person_and_stays_a_difference():
    view = build_ic_view(Client(TABLES, p=0.3), GID, "2026-03")

    assert view["summary"]["person"] == {"lines": 1, "euros": 500.0}
    assert view["eliminated"] == 1000.0
    assert any(d["reason"] == "needs a person" for d in view["differences"])


def test_the_view_states_the_gate_and_that_the_measurement_is_synthetic():
    view = build_ic_view(Client(TABLES), GID, "2026-03")

    assert view["auto_match_p"] == 0.80
    assert "synthetic" in view["caveat"]


def test_an_unknown_group_is_an_error_not_an_empty_view():
    with pytest.raises(ValueError):
        build_ic_view(Client(TABLES), "GRP-Nope", "2026-03")


def test_a_read_without_a_total_is_not_trusted():
    with pytest.raises(RuntimeError):
        build_ic_view(Client(TABLES, total_missing=True), GID, "2026-03")


def test_on_the_v1_path_the_endpoint_says_it_needs_v2(monkeypatch):
    from fastapi.testclient import TestClient
    import src.app as app_module
    monkeypatch.setattr(app_module, "_use_v2", False)

    body = TestClient(app_module.app).get("/api/cfo/group/ic", params={"group_id": GID, "month": "2026-03"}).json()

    assert body == {"error": "needs the Aito v2 API"}


def test_the_endpoint_answers_for_a_known_group(monkeypatch):
    from fastapi.testclient import TestClient
    import src.app as app_module
    monkeypatch.setattr(app_module, "_use_v2", True)
    monkeypatch.setattr(app_module, "v2_client", Client(TABLES, p=0.9))

    body = TestClient(app_module.app).get("/api/cfo/group/ic", params={"group_id": GID, "month": "2026-03"}).json()

    assert body["summary"]["auto"]["lines"] == 1
    groups = TestClient(app_module.app).get("/api/cfo/groups").json()["groups"]
    assert groups == [{"group_id": GID, "parent": "P", "members": ["P", "S1"]}]


def test_a_sale_auto_matched_in_february_is_not_offered_again_in_march():
    feb = {**PURCHASES[1], "purchase_id": "FEB-B", "booked": "2026-02-27", "amount": 500.0}
    sale_feb = {**SALES[1], "ic_reference": "R9", "booked": "2026-02-20"}
    mar = {**PURCHASES[1], "purchase_id": "MAR-B", "booked": "2026-03-05", "amount": 500.0}
    tables = {**TABLES, "intercompany_sales": [SALES[0], sale_feb],
              "intercompany_purchases": [PURCHASES[0], feb, mar]}

    view = build_ic_view(Client(tables, p=0.9), GID, "2026-03")

    march_line = next(m for m in view["matches"] if m["purchase_id"] == "MAR-B")
    assert (march_line["decision"], march_line["reason"]) == ("person", "sale already matched")


def test_the_group_view_is_cached_like_the_other_cfo_endpoints(monkeypatch):
    # Up to ~150 _predict calls and a full customers read per load.
    from fastapi.testclient import TestClient
    import src.app as app_module
    from src import cache
    store = {}
    monkeypatch.setattr(cache, "get", lambda key: store.get(key))
    monkeypatch.setattr(cache, "set", lambda key, value, ttl=0, local_only=False: store.__setitem__(key, value))
    client = Client(TABLES, p=0.9)
    calls = []
    original = client.query
    client.query = lambda body: calls.append(body) or original(body)
    monkeypatch.setattr(app_module, "_use_v2", True)
    monkeypatch.setattr(app_module, "v2_client", client)
    http = TestClient(app_module.app)
    params = {"group_id": GID, "month": "2026-03"}

    http.get("/api/cfo/group/ic", params=params)
    http.get("/api/cfo/group/ic", params=params)

    assert len(calls) == 1


def test_the_groups_list_refuses_a_read_without_a_total(monkeypatch):
    from fastapi.testclient import TestClient
    import src.app as app_module
    monkeypatch.setattr(app_module, "_use_v2", True)
    monkeypatch.setattr(app_module, "v2_client", Client(TABLES, total_missing=True))

    body = TestClient(app_module.app).get("/api/cfo/groups").json()

    assert body["groups"] == [] and "total" in body["error"]

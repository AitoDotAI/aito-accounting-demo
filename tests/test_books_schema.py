"""The step-2 tables' schemas match what the generators write (ADR 0034, 0035, 0036).

A column the generator writes but the schema lacks would fail the load; a
measuring-only field (the true answer the matcher is scored against) must
never reach Aito, or the matcher would be handed the answer.
"""

import pytest

from data.books_model import generate_books, load_seasonality, load_statement_rows
from data.groups_model import group_member_rows, ic_pairs_table, intercompany_pairs
from src.books_schema import BOOKS_ORDER, BOOKS_SCHEMAS, MEASURING_ONLY, for_aito
from src.data_loader_v2 import build_order


def generated_tables():
    customer = {"customer_id": "CUST-9400", "name": "Tähti Retail Oy", "size_tier": "small"}
    purchases = [{"invoice_id": f"I{i}", "customer_id": "CUST-9400", "invoice_date": f"2025-{m:02d}-10",
                  "amount": 1000.0, "gl_code": gl, "routed": True}
                 for i, (m, gl) in enumerate((m, gl) for m in range(1, 13) for gl in ("4400", "5400", "5100"))]
    purchases += [{**p, "invoice_id": p["invoice_id"] + "b", "invoice_date": "2026" + p["invoice_date"][4:]}
                  for p in purchases]
    books = generate_books(customer, purchases, load_statement_rows(), load_seasonality())
    group = {"group_id": "GRP-Tähti", "parent": "CUST-9401", "members": ["CUST-9400", "CUST-9401"]}
    revenue = {"CUST-9400": {f"2025-{m:02d}": 50_000.0 for m in range(1, 13)}}
    sales, ic_purchases = intercompany_pairs(group, revenue)
    return {
        "sales_invoices": books["sales_invoices"], "receipts": books["receipts"], "payroll": books["payroll"],
        "budgets": books["budgets"], "inventory": books["inventory"],
        "opening_balances": [books["opening_balance"]], "profiles": [books["profile"]],
        "ic_group_members": group_member_rows([group]), "intercompany_sales": sales,
        "intercompany_purchases": ic_purchases, "ic_pairs": ic_pairs_table(sales, ic_purchases),
    }


TABLES = generated_tables()


@pytest.mark.parametrize("table", sorted(TABLES))
def test_every_generated_column_has_a_schema_column(table):
    written = {k for row in TABLES[table] for k in row} - MEASURING_ONLY.get(table, set())
    assert written <= set(BOOKS_SCHEMAS[table]["columns"]), written - set(BOOKS_SCHEMAS[table]["columns"])


def test_every_step2_table_has_a_schema_and_a_place_in_the_order():
    assert set(BOOKS_SCHEMAS) == set(TABLES) == set(BOOKS_ORDER)


def test_the_true_answer_never_reaches_aito():
    rows = for_aito("intercompany_purchases", TABLES["intercompany_purchases"])

    assert all("true_reference" not in r for r in rows)


def test_a_column_missing_from_a_row_is_sent_as_null_only_where_the_schema_allows():
    rows = for_aito("intercompany_purchases", [{"purchase_id": "X", "group_id": "G", "buyer": "B",
                                                 "amount": 1.0, "booked": "2026-01-01", "description": "x",
                                                 "ic_reference": None, "seller": None, "kind": None}])
    assert rows[0]["seller"] is None
    with pytest.raises(ValueError):
        for_aito("intercompany_purchases", [{"purchase_id": None, "group_id": "G", "buyer": "B",
                                              "amount": 1.0, "booked": "2026-01-01", "description": "x"}])


def test_links_point_only_at_tables_created_earlier():
    order = build_order(["customers"], books=True)
    for i, table in enumerate(order):
        schema = BOOKS_SCHEMAS.get(table)
        if not schema:
            continue
        for column in schema["columns"].values():
            if "link" in column:
                assert column["link"].split(".")[0] in order[:i], (table, column["link"])


def test_the_books_tables_are_built_only_when_asked_for():
    assert not set(BOOKS_ORDER) & set(build_order(["customers", "invoices"], books=False))
    assert set(BOOKS_ORDER) <= set(build_order(["customers"], books=True))


def test_building_with_books_creates_loads_and_optimizes_each_table_in_order(tmp_path, monkeypatch):
    import json
    import src.data_loader_v2 as loader
    books = tmp_path / "books"
    books.mkdir()
    for table, rows in TABLES.items():
        (books / f"{table}.json").write_text(json.dumps(rows, ensure_ascii=False))
    monkeypatch.setattr(loader, "DATA_DIR", tmp_path)
    monkeypatch.setattr("src.cache_versions.init", lambda client: None)
    monkeypatch.setattr("src.cache_versions.bump", lambda keys: None)

    class Recorder:
        _env = "v2-demo"

        def __init__(self):
            self.calls = []

        def create_collection(self, name, columns):
            self.calls.append(("create", name))

        def insert_batch(self, name, rows):
            assert all("true_reference" not in r for r in rows)
            self.calls.append(("insert", name, len(rows)))
            return len(rows)

        def optimize(self, name):
            self.calls.append(("optimize", name))

    client = Recorder()
    loader.build(client, [], books=True)

    created = [c[1] for c in client.calls if c[0] == "create"]
    assert created == BOOKS_ORDER
    assert {c[1]: c[2] for c in client.calls if c[0] == "insert"} == {t: len(TABLES[t]) for t in BOOKS_ORDER}


def test_a_missing_books_file_says_how_to_make_it(tmp_path, monkeypatch):
    import src.data_loader_v2 as loader
    monkeypatch.setattr(loader, "DATA_DIR", tmp_path)

    with pytest.raises(FileNotFoundError, match="generate_books.py"):
        loader.load_books_rows("payroll")

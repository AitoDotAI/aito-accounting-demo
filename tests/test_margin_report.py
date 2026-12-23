"""The margin card: a rolling 3-month margin with its range (ADR 0034, decided 22.12).

It needs the step-2 books (sales, payroll, stock). Until they are loaded it
says so and shows no number: a margin from costs alone would be invented.
"""

from src.aito_client import AitoError
from src.margin_report import NEEDS_STEP2, margin_card

TENANT = "CUST-9500"


class Books:
    """Search answers for the step-2 tables and the purchase invoices."""

    def __init__(self, tables=None, missing=False):
        self.tables, self.missing = tables or {}, missing

    def search(self, table, where, limit=10):
        if self.missing and table != "invoices":
            raise AitoError(f"table {table} not found", 404)
        rows = [r for r in self.tables.get(table, []) if all(r.get(k) == v for k, v in where.items())]
        return {"hits": rows, "total": len(rows)}


def month_rows(month, revenue, payroll, materials_used, other_costs, materials_bought=0.0):
    return {
        "sales_invoices": [{"customer_id": TENANT, "invoice_date": f"{month}-10", "amount": revenue}],
        "payroll": [{"customer_id": TENANT, "date": f"{month}-15", "amount": payroll}],
        "inventory": [{"customer_id": TENANT, "month": month, "materials_expensed": materials_used,
                       "materials_purchased": materials_bought}],
        "invoices": [{"customer_id": TENANT, "invoice_date": f"{month}-05", "amount": other_costs,
                      "gl_code": "5100", "routed": True},
                     {"customer_id": TENANT, "invoice_date": f"{month}-06", "amount": materials_bought,
                      "gl_code": "4400", "routed": True}],
    }


def books(*months):
    tables = {}
    for m in months:
        for table, rows in month_rows(*m).items():
            tables.setdefault(table, []).extend(rows)
    return tables


THREE_MONTHS = books(("2026-01", 100.0, 30.0, 40.0, 10.0, 90.0),   # margin 20%
                     ("2026-02", 100.0, 30.0, 40.0, 20.0, 0.0),    # margin 10%
                     ("2026-03", 200.0, 60.0, 80.0, 20.0, 0.0))    # margin 20%


def test_without_the_step2_books_there_is_no_number_only_the_reason():
    card = margin_card(Books(missing=True), TENANT, "2026-03")

    assert card == {"available": False, "reason": NEEDS_STEP2}


def test_the_rolling_margin_is_over_three_months_of_sums():
    card = margin_card(Books(THREE_MONTHS), TENANT, "2026-03")

    # (400 revenue - 120 payroll - 160 materials used - 50 other) / 400
    assert card["available"] and card["rolling_3m_pct"] == 17.5


def test_the_range_is_the_three_monthly_margins():
    card = margin_card(Books(THREE_MONTHS), TENANT, "2026-03")

    assert (card["range_low_pct"], card["range_high_pct"]) == (10.0, 20.0)
    assert [m["margin_pct"] for m in card["months"]] == [20.0, 10.0, 20.0]


def test_materials_count_as_used_not_as_bought():
    # January bought 90 of materials but used 40: the margin counts the 40.
    card = margin_card(Books(THREE_MONTHS), TENANT, "2026-03")

    assert card["months"][0]["margin_pct"] == 20.0


def test_a_month_without_sales_is_no_margin_not_minus_infinity():
    tables = books(("2026-01", 100.0, 30.0, 40.0, 10.0), ("2026-02", 0.0, 30.0, 0.0, 10.0),
                   ("2026-03", 100.0, 30.0, 40.0, 10.0))
    card = margin_card(Books(tables), TENANT, "2026-03")

    assert card["months"][1]["margin_pct"] is None


def test_the_endpoint_says_it_needs_step2_data_until_the_books_are_loaded(monkeypatch):
    from fastapi.testclient import TestClient
    import src.app as app_module
    monkeypatch.setattr(app_module, "v2_client", Books(missing=True))

    body = TestClient(app_module.app).get("/api/cfo/margin", params={"customer_id": TENANT, "month": "2026-03"}).json()

    assert body == {"available": False, "reason": NEEDS_STEP2}


def test_the_endpoint_refuses_a_month_that_is_not_yyyy_mm(monkeypatch):
    from fastapi.testclient import TestClient
    import src.app as app_module

    response = TestClient(app_module.app).get("/api/cfo/margin", params={"customer_id": TENANT, "month": "March"})

    assert response.status_code == 400

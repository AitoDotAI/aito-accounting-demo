"""Aito `_relate`: what is unusual in one month against the population's other months."""

from aito_why import MIN_ROWS, RELATE_LIMIT, month_range, read_lifts, relate_query, unusual_this_month
from aito_why.months import shift_month

SCOPE = {"customer_id": "T1", "routed": True}


def test_a_month_is_a_half_open_date_range():
    assert month_range("2026-12", "invoice_date") == {"invoice_date": {"$gte": "2026-12-01", "$lt": "2027-01-01"}}
    assert shift_month("2026-01", -1) == "2025-12"


def test_the_query_is_this_month_given_the_scope_with_the_scope_as_an_explicit_and():
    body = relate_query("invoices", SCOPE, "2026-03", "vendor", date_field="invoice_date")

    assert body == {
        "from": "invoices",
        # A v2 relate given a multi-key dict keeps one key silently; $and keeps all.
        "where": {"$on": [{"invoice_date": {"$gte": "2026-03-01", "$lt": "2026-04-01"}},
                          {"$and": [{"customer_id": "T1"}, {"routed": True}]}]},
        "relate": ["vendor"], "select": ["related", "lift", "fs"], "orderBy": "lift",
        "limit": RELATE_LIMIT,
    }


def test_a_single_condition_scope_is_sent_as_it_is():
    body = relate_query("orders", {"shop_id": "S1"}, "2026-03", "product", date_field="day")

    assert body["where"]["$on"][1] == {"shop_id": "S1"}


def hit(value, lift, on=10.0, cond=40.0, field="vendor"):
    return {"related": {field: value}, "lift": lift, "fs": {"f": 50.0, "fOnCondition": on, "fCondition": cond}}


def test_lifts_are_read_rounded_with_their_counts_in_either_api_shape():
    response = {"hits": [hit("A", 9.2345), hit({"$has": "B"}, 0.5, on=2.0)]}

    assert read_lifts(response, "vendor") == {
        "A": {"lift": 9.23, "in_month": 10, "rows_in_month": 40},
        "B": {"lift": 0.5, "in_month": 2, "rows_in_month": 40},
    }


def test_below_the_row_floor_nothing_is_asked():
    asked = []

    result = unusual_this_month(asked.append, "invoices", SCOPE, "2026-03", "vendor",
                                rows_in_month=MIN_ROWS - 1, date_field="invoice_date")

    assert asked == [] and result == {"lifts": {}, "too_few_rows": True, "min_rows": MIN_ROWS}


def test_at_the_floor_one_query_is_sent_and_its_lifts_returned():
    sent = []

    def query(body):
        sent.append(body)
        return {"hits": [hit("A", 2.0)]}

    result = unusual_this_month(query, "invoices", SCOPE, "2026-03", "vendor",
                                rows_in_month=MIN_ROWS, date_field="invoice_date")

    assert sent == [relate_query("invoices", SCOPE, "2026-03", "vendor", date_field="invoice_date")]
    assert result == {"lifts": {"A": {"lift": 2.0, "in_month": 10, "rows_in_month": 40}},
                      "too_few_rows": False, "min_rows": MIN_ROWS}


# ── A table that stores the month itself ("YYYY-MM"), not a date ─────

def test_a_month_field_selects_the_month_by_its_own_value():
    # On a "YYYY-MM" field, April's date range selects May ("2026-04" <
    # "2026-04-01" <= "2026-05" < "2026-05-01"), without an error. A month
    # field is matched exactly.
    body = relate_query("orders", {"shop_id": "S1"}, "2026-04", "product", month_field="month")

    assert body["where"]["$on"][0] == {"month": "2026-04"}


def test_unusual_this_month_passes_the_month_field_through():
    sent = []

    def query(body):
        sent.append(body)
        return {"hits": []}

    unusual_this_month(query, "orders", {"shop_id": "S1"}, "2026-04", "product",
                       rows_in_month=MIN_ROWS, month_field="month")

    assert sent == [relate_query("orders", {"shop_id": "S1"}, "2026-04", "product", month_field="month")]


def test_the_month_must_be_selected_by_exactly_one_field():
    for fields in ({}, {"date_field": "day", "month_field": "month"}):
        try:
            relate_query("orders", {"shop_id": "S1"}, "2026-04", "product", **fields)
        except ValueError as exc:
            assert "date_field or month_field" in str(exc)
        else:
            raise AssertionError(f"{fields} was accepted")

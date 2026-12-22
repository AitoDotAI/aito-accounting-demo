"""What is unusual about one tenant's month, as Aito's `_relate` lift (ADR 0033, step 3).

The condition is "this month GIVEN this tenant", written as an `$on`
proposition so the lift is measured against the tenant's own other months.
Verified on the engine by the probe workflow (probe-relate-month.yml): with
the tenant as plain evidence instead, every tenant's base rate dilutes the
lift and a vendor new to this tenant reads as ordinary.
"""

from src.spend_report import CAPEX_ACCOUNT
from src.unusual_this_month import MIN_INVOICES_FOR_LIFT, RELATE_LIMIT, unusual_this_month

TENANT = "CUST-0000"


class RelateClient:
    """Records the query the way both Aito clients build it in relate_features."""

    def __init__(self, hits):
        self.hits = hits
        self.queries = []

    def relate_features(self, table, population_where, target, relate_fields, limit=None):
        self.queries.append({"from": table, "where": {"$on": [target, population_where]},
                             "relate": relate_fields, "limit": limit})
        return {"hits": self.hits}


def hit(vendor, lift, on_condition=10.0):
    return {"related": {"vendor": vendor}, "lift": lift,
            "fs": {"f": 50.0, "fOnCondition": on_condition, "fCondition": 40.0, "n": 480.0}}


def test_the_month_is_scoped_to_the_tenant_with_on():
    client = RelateClient([hit("Uusi Toimittaja Oy", 9.2)])

    unusual_this_month(client, TENANT, "2026-03", "vendor", invoices_in_month=40)

    where = client.queries[0]["where"]
    assert where == {"$on": [
        {"invoice_date": {"$gte": "2026-03-01", "$lt": "2026-04-01"}},
        # Booked invoices only, like the sums: pending ones would dilute the
        # month (probe: lift 9.2 -> 3.5 with 60 pending rows in it).
        # Capex (account 1600) is not spend, as in the sums (probe: a capex
        # vendor in the month took the top lift, 9.2 -> 6.0 for the real one).
        {"customer_id": TENANT, "routed": True, "gl_code": {"$not": CAPEX_ACCOUNT}},
    ]}
    assert client.queries[0]["relate"] == ["vendor"]


def test_every_value_in_the_month_is_asked_for_not_the_default_few():
    # A vendor past the result limit would read "not unusual" unasked.
    client = RelateClient([])

    unusual_this_month(client, TENANT, "2026-03", "vendor", invoices_in_month=40)

    assert client.queries[0]["limit"] == RELATE_LIMIT >= 500


def test_the_v1_shape_of_a_related_value_is_read_too():
    # v1 answers {"vendor": {"$has": "X"}}, v2 {"vendor": "X"}.
    client = RelateClient([{"related": {"vendor": {"$has": "Uusi Toimittaja Oy"}}, "lift": 9.2,
                            "fs": {"fOnCondition": 10.0, "fCondition": 40.0}}])

    result = unusual_this_month(client, TENANT, "2026-03", "vendor", invoices_in_month=40)

    assert "Uusi Toimittaja Oy" in result["lifts"]


def test_each_value_carries_its_lift_and_counts():
    client = RelateClient([hit("Uusi Toimittaja Oy", 9.198), hit("Kesko Oyj", 0.778, on_condition=4.0)])

    result = unusual_this_month(client, TENANT, "2026-03", "vendor", invoices_in_month=40)

    assert result["lifts"]["Uusi Toimittaja Oy"] == {"lift": 9.2, "in_month": 10, "invoices_in_month": 40}
    assert result["lifts"]["Kesko Oyj"]["lift"] == 0.78


def test_december_reaches_into_the_next_year():
    client = RelateClient([])

    unusual_this_month(client, TENANT, "2025-12", "vendor", invoices_in_month=40)

    month = client.queries[0]["where"]["$on"][0]["invoice_date"]
    assert month == {"$gte": "2025-12-01", "$lt": "2026-01-01"}


def test_too_few_invoices_gives_no_lift_and_asks_aito_nothing():
    # One new invoice in a month of five would read as a dramatic driver.
    client = RelateClient([hit("Uusi Toimittaja Oy", 9.2)])

    result = unusual_this_month(client, TENANT, "2026-03", "vendor",
                                invoices_in_month=MIN_INVOICES_FOR_LIFT - 1)

    assert result == {"lifts": {}, "too_few_invoices": True,
                      "min_invoices": MIN_INVOICES_FOR_LIFT}
    assert client.queries == []


def test_the_floor_is_twenty_invoices():
    assert MIN_INVOICES_FOR_LIFT == 20

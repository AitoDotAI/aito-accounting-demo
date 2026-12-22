"""What is unusual about one tenant's month: Aito's `_relate` lift (ADR 0033, step 3).

The CFO view ranks the drivers of a change by euros (src/spend_report.py).
This module adds the column beside it: how much more often a vendor,
category or cost centre appears in this month than in the tenant's other
months. It counts rows, not euros, so a regular vendor billing more is
large in euros and ordinary here, and a new vendor's first invoice is the
reverse. Both are worth seeing.
"""

from src.spend_report import shift_month

# A lift from a handful of rows is noise: one new invoice in a month of five
# would read as a dramatic driver. At 20, a single invoice is at most 5% of
# the month. In the fixture 20% of tenant-months reach it (ADR 0033).
MIN_INVOICES_FOR_LIFT = 20


def month_range(month: str) -> dict:
    # `invoice_date` is a String "YYYY-MM-DD"; a $gte/$lt range on it selects
    # exactly the month's rows (verified by probe-relate-month.yml), so the
    # schema needs no separate period field.
    return {"invoice_date": {"$gte": f"{month}-01", "$lt": f"{shift_month(month, 1)}-01"}}


def unusual_this_month(client, customer_id: str, month: str, field: str,
                       invoices_in_month: int) -> dict:
    """Lift of each value of `field` in `month`, against the tenant's own other months.

    The condition is the `$on` proposition "this month GIVEN this tenant":
    the population is the tenant's rows, so the base rate is the tenant's,
    not every tenant's. With `customer_id` as ordinary evidence instead, a
    vendor this tenant has never used but others use every month read as
    ordinary (lift 1.4 against 9.2 on the probe's data).
    """
    if invoices_in_month < MIN_INVOICES_FOR_LIFT:
        return {"lifts": {}, "too_few_invoices": True, "min_invoices": MIN_INVOICES_FOR_LIFT}

    response = client.query({
        "from": "invoices",
        # The scope is the tenant's BOOKED invoices, as in the euro sums: a
        # pending invoice is not in the books, and the generator dates them
        # all in the last weeks, so counting them dilutes those months
        # (probe-relate-month.yml: 9.2 -> 3.5). Two conditions in the scope
        # are verified by the same probe.
        "where": {"$on": [month_range(month), {"customer_id": customer_id, "routed": True}]},
        "relate": [field],
        "select": ["related", "lift", "fs"],
        "orderBy": "lift",
        "limit": 50,
    })
    lifts = {}
    for hit in response.get("hits", []):
        value = hit["related"][field]
        lifts[value] = {
            "lift": round(hit["lift"], 2),
            "in_month": int(hit["fs"]["fOnCondition"]),
            "invoices_in_month": int(hit["fs"]["fCondition"]),
        }
    return {"lifts": lifts, "too_few_invoices": False, "min_invoices": MIN_INVOICES_FOR_LIFT}

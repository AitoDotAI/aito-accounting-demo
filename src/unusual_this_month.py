"""What is unusual about one tenant's month: Aito's `_relate` lift (ADR 0033, step 3).

The CFO view ranks the drivers of a change by euros (src/spend_report.py).
This module adds the column beside it: how much more often a vendor,
category or cost centre appears in this month than in the tenant's other
months. It counts rows, not euros, so a regular vendor billing more is
large in euros and ordinary here, and a new vendor's first invoice is the
reverse. Both are worth seeing.
"""

import aito_why

from src.spend_report import CAPEX_ACCOUNT

# At 20 invoices a single one is at most 5% of the month; below it a lift is
# noise. In the fixture 20% of tenant-months reach it (ADR 0033).
MIN_INVOICES_FOR_LIFT = aito_why.MIN_ROWS
RELATE_LIMIT = aito_why.RELATE_LIMIT


def month_range(month: str) -> dict:
    # `invoice_date` is a String "YYYY-MM-DD"; the range is verified by
    # probe-relate-month.yml.
    return aito_why.month_range(month, "invoice_date")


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

    # `relate_features` sends `{"$on": [<month>, <scope>]}` on either API.
    # The scope is the tenant's BOOKED invoices, as in the euro sums: a
    # pending invoice is not in the books, and the generator dates them all
    # in the last weeks, so counting them dilutes those months
    # (probe-relate-month.yml: 9.2 -> 3.5). Two conditions in the scope are
    # verified by the same probe. Capex is left out too, as in the sums: a
    # capex vendor in the month otherwise took the top lift (probe: the real
    # driver fell 9.2 -> 6.0). `$not` in the scope is verified on v2.
    scope = {"customer_id": customer_id, "routed": True, "gl_code": {"$not": CAPEX_ACCOUNT}}
    # The app's own client sends it, on v1 or v2; on v2 its body is
    # `aito_why.relate_query`'s (tests/test_aito_why_in_the_app.py).
    response = client.relate_features("invoices", scope, month_range(month), [field],
                                      limit=RELATE_LIMIT)
    lifts = {value: {"lift": lift["lift"], "in_month": lift["in_month"],
                     "invoices_in_month": lift["rows_in_month"]}
             for value, lift in aito_why.read_lifts(response, field).items()}
    return {"lifts": lifts, "too_few_invoices": False, "min_invoices": MIN_INVOICES_FOR_LIFT}

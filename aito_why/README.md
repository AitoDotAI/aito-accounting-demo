# aito-why

Why a number moved, in two parts:

- **The split** (`split_change`): how much each value of a field (vendor,
  account, product) moved a month's total from the month before. It is a
  sum, exact to the cent, and the parts add up to the change.
- **What is unusual** (`unusual_this_month`): Aito's `_relate` lift of
  each value in the month against the scope's other months. The scope
  (one tenant, one shop) is the population, through an `$on` proposition.
  Below 20 rows in a month no lift is asked for, because it would be
  noise.
- **Where it is heading** (`seasonal_range`): the next months of a
  `{month: value}` series as a point and a range. It is seasonal-naive,
  scaled by the recent trend, with the range taken from the method's own
  replayed errors. It is arithmetic, not an Aito prediction. **A month
  missing from the series counts as 0.** `ratios_replayed` returns the raw
  replayed actual/forecast ratios.

It was extracted from the CFO view of the
[Aito accounting demo](https://github.com/AitoDotAI/aito-accounting-demo)
(ADR 0033). It has no dependencies: you pass a function that sends a v2
`_query` body to Aito.

```python
from aito_why import split_change, unusual_this_month

drivers = split_change(rows, "2026-03", "vendor", month_of=lambda r: r["date"][:7])
unusual = unusual_this_month(client.query, "invoices", {"customer_id": "T1"}, "2026-03", "vendor",
                             rows_in_month=271, date_field="invoice_date")
```

The month is selected by a date field (`date_field`, "YYYY-MM-DD", as a
half-open range) or, for a table that stores the month itself as
"YYYY-MM", by `month_field`, matched exactly. Pass one of the two: a date
range on a "YYYY-MM" field selects the *next* month's rows instead, without
an error (measured on Aito v2.14.1).

Install from another repository, pinned by commit:

    pip install "aito-why @ git+https://github.com/AitoDotAI/aito-accounting-demo@<commit>#subdirectory=aito_why"

A scope is a condition, not a boundary: it decides which rows the lift is
measured over, but it does not keep data apart. Where data must be kept
apart, use a database per customer.

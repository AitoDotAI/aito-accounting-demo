# 0038. "Why it moved" as an installable package, `aito_why/`

**Date:** 2026-12-23
**Status:** proposed

## Context

The CFO view (ADR 0033) answers "why did spend move this month?" in two
parts. The first is a sum: the month's change split by vendor, account or
cost centre, exact to the cent. The second is Aito: a `_relate` lift saying
which values appear more often than usual this month, measured against
the tenant's own other months through an `$on` proposition, and not asked
below 20 invoices.

Other Aito demos need the same answer over their own data, such as a BI
dashboard over orders. Copying the code would let the copies drift. The
`$on` scope, the explicit `$and` (a v2 relate otherwise keeps one key of a
multi-key condition silently) and the row floor were each learned by
measurement, and a copy can lose any of them.

## Decision

The generic part moves into `aito_why/`, a package with its own
`pyproject.toml`, README and tests, and no dependencies. It imports
nothing from the app.

- `split_change(rows, month, by, month_of=…)` is the exact split.
- `relate_query`, `read_lifts` and `unusual_this_month(query, table, scope, month, field, rows_in_month, date_field=…)`
  are the lift. `query` is any function that sends a v2 `_query` body.
- `MIN_ROWS` (20) and `RELATE_LIMIT` (1000) are the thresholds, unchanged.
- `seasonal_range(series, last, horizon=3, trend_months=3)` is "where it
  is heading", for any monthly series (added 23.12.2026). A missing month
  counts as 0. It also returns the replayed ratios.
  `src/spend_report.forecast_range` calls it.

The app installs the package from its path (`[tool.uv.sources]`).
`src/spend_report.py` and `src/unusual_this_month.py` keep their names and
answers, and delegate to it. The app still sends the relate through its
own client, because that client serves the v1 API too. A test holds the
client's v2 body byte-for-byte to `aito_why.relate_query`.

Other repositories install it pinned by commit:

    aito-why @ git+https://github.com/AitoDotAI/aito-accounting-demo@<commit>#subdirectory=aito_why

## Aito usage

The same `_relate` as ADR 0033, unchanged:
`{"$on": [<month range>, <scope as $and>]}`, relating one field,
`orderBy: lift`, `limit: 1000`.

## Acceptance criteria

- The CFO view's reports are identical before and after the move. The
  existing tests pass unchanged, and a dump of six full reports over the
  fixture is byte-identical.
- `aito_why/tests` passes on its own, with nothing from the app installed.
- Another repository can install the package from a pinned commit.

## Demo impact

None. The CFO view shows the same numbers.

## Out of scope

- Publishing to PyPI. Pinning by commit is enough while two demos use it.
- Moving the `$why` line checks (`src/cfo_lines.py`). They depend on the
  invoice schema and the anomaly service.

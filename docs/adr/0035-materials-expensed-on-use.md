# 0035. Materials are expensed on use, through stock

**Date:** 2026-12-22
**Status:** proposed (generator change behind tests, loaded nowhere)

## Context

ADR 0034's books expensed every purchase invoice the month it was booked.
Small tenants book a few large invoices a month, so their monthly margin
swung by tens of points (median standard deviation 39.4 pp for small
tenants, 7.8 pp for enterprise). Real books do not expense materials when
they are bought. Materials go into stock and are expensed when used:
*aine- ja tarvikekäyttö* is purchases less the change in stock. The CPO
decided this is the honest fix and that it gets its own ADR (ADR 0034,
"Decided").

## Source

Days of stock per industry, from the same Statistics Finland table as the
margins (StatFin 13vx, ADR 0034): *Vaihto-omaisuus yhteensä* (inventories)
divided by *Aine- ja tarvikekäyttö* (materials use), times 365. This is
the new column `inventory_days_of_materials` in
`data/sources/statfin_13vx_financial_statements.csv`. The query in
`statfin_13vx_query.json` now also asks for `yri_Vas_Vaiht_Omais`; the
re-fetch left every existing column identical. 2024 examples: trade (G)
SME 60.3 days, restaurants (I56) 26.2, transport (H) 16.8.

Inventories include work in progress and, for some industries, property
held for sale, so service rows read high (consulting M70 about 336 days,
large construction 283). For those rows the figure is not materials on a
shelf. It only sizes the opening buffer and does not change any month's
expense.

## Decision

- Materials purchases (GL 4100, 4400) go into stock.
- A month's materials expense is the year's materials purchases in
  proportion to the month's revenue. A year expenses exactly what it
  bought, so yearly EBITDA is unchanged. A month expenses in step with
  what it sold, however lumpy the buying.
- Opening stock is the row's days of stock times the first year's
  materials purchases. Where purchase timing would take stock below zero,
  it is raised by the shortfall. The raise is recorded per tenant
  (`stock_raised_by`), not hidden.
- External services and other costs stay expensed as invoiced. Periodising
  prepaid costs (rent, insurance, licences) would be a further step. The
  fixture has no period fields to say which invoices those are.
- Output: an `inventory` table per tenant and month, with materials
  purchased, materials expensed and closing stock, plus the opening stock
  on the opening balance.

## Measured on the real fixture (all 255 tenants, 2026-12-22)

| | before (expensed as bought) | after (expensed on use) |
|---|---|---|
| small, monthly | 39.4 pp | 33.3 pp |
| small, rolling 3 months | 20.4 pp | 17.2 pp |
| enterprise, monthly | 7.8 pp | 6.7 pp |
| enterprise, rolling 3 months | 5.1 pp | 3.4 pp |

All figures are the median standard deviation of EBITDA %. Yearly EBITDA
still equals the published row for every tenant. 69 tenants needed their
opening stock raised above the industry's days.

**The step helps less than hoped, and the reason is measured.** Materials
are only 19-28% of booked purchases in the fixture (median by tier). For
small tenants the other lines are just as lumpy: the median coefficient of
monthly variation is 1.15 for external services, 0.77 for other costs and
1.10 for materials. So most of the remaining noise is how the existing
purchase generator draws a small tenant's invoices, not missing accounting.
The margin view's rolling 3 months, shown with its range (ADR 0034),
remains the right presentation. A small tenant's margin is honestly noisier
than an enterprise's.

## Acceptance criteria

- A year's materials expense equals its materials purchases, to the cent.
- Within a year, materials expense is a constant share of revenue.
- Stock never goes below zero. Every month's closing stock equals the
  opening stock plus purchases minus expense.
- Opening stock is at least the industry's days of stock, and a raise is
  reported.
- On a tenant buying materials in two lots a year, the monthly margin
  spread falls to under a third of what expensing on purchase gives.

All are tests in `tests/test_books_model.py`, mutation-checked.

## Out of scope

- Periodising prepaid services and other costs (no period data).
- Changing the existing purchase fixture.
- Stock valuation methods (FIFO and the like), stock write-downs and
  stocktaking differences.

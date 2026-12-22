# 0034. The books beyond spend: sales, payroll, budget and cash, generated from published Finnish ratios

**Date:** 2026-12-22
**Status:** proposed (design only; no generator code yet). Loading the
result into the shared Aito instance needs Antti's yes.

## Context

ADR 0033's CFO view shows spend only, because the fixture holds purchase
invoices and nothing else. A CFO asks about margin, cash, runway,
receivables and "against budget". Those need four more kinds of data. Each
has to look like real books and be checkable against a published source.
"Realistic" must be something a reader can verify, not a claim.

Two facts shape the design:

- **The tenants have no industry.** `customers.json` carries a name and a
  size tier. About half the names end in an industry word ("Tornio
  Construction Oy"); the rest are generic ("… Group", "… Holding").
- **The purchase invoices are the anchor.** Every new number is derived
  from the tenant's own booked purchases and a published ratio, so the
  new data agrees with the spend the CFO view already shows.

## Sources

| What | Source | Where |
|---|---|---|
| Cost structure and EBITDA margin by industry and size class | Statistics Finland, *Yritysten tilinpäätöstiedot (yritysyksikkö)*, StatFin table **13vx**, years 2023-2024, SME (`0-3`) and large (`4`) | `data/sources/statfin_13vx_financial_statements.csv`; the exact PxWeb query is `data/sources/statfin_13vx_query.json` (retrieved 2026-12-22; table updated 2026-10-01). StatFin is open data (CC BY 4.0); attribution: Tilastokeskus, yritysten rakenne- ja tilinpäätöstilasto. |
| Days to collect receivables | Asiakastieto, *Kassanhallinta: toimialoilla on isot erot myyntisaatavien kierrossa*, 11.11.2020 | 27 days across ~8,000 Finnish financial statements. The article calls it both "keskimäärin" (average) and "mediaani" (median), so it is used as a centre, not as a precise statistic. Retail about 3 days (card and cash sales); law firms 61 days; ship builders over 60. Typical SME payment term 7-14 days; 30-60 days common in international trade. |

Each ratio is the published value divided by published turnover, for the
tenant's industry row and size class. Manufacturing (C) has no 2024 row in
13vx, so it uses 2023. The rows are as fetched, not adjusted.

What these sources do not give, and how the design handles it:

- Month-to-month seasonality of sales. It is taken from the tenant's own
  purchase seasonality (a business buys before it sells), not invented.
- Payment-delay distributions per industry beyond the article's examples.
  The industry list is coarser than the article's; the mapping is in the
  table below and is a stated choice.
- Opening cash. 13vx gives *financial assets* (cash plus receivables plus
  short-term investments) as a share of turnover. The opening cash is
  sized from that share minus the receivables the generator itself
  creates. It is labelled as derived.

## Decision

### 1. An industry per tenant, from its name

| Name word | 13vx row |
|---|---|
| Construction, Building | F |
| Logistics, Marine, Transport | H |
| Retail | G47 |
| Software, Digital, Networks | J62 |
| Consulting | M70 |
| Engineering | M71 |
| Manufacturing, Steel, Machinery, Chemicals, Packaging, Pharma, Automotive, Robotics, Industries, Forest, Mining | C (2023) |
| Energy | D |
| anything else (Group, Holding, Ventures, Capital, Financial, Partners, Property, ...) | BTSXK (all industries B-S, excl. finance) |

Financial-sector names (Financial, Capital) map to BTSXK, because 13vx
excludes finance (K). That is a known mismatch, and the page names the row
it used. Size class: tiers *enterprise* and *large* use the large-company
row; *midmarket* and *small* use the SME row.

### 2. Revenue, from purchases

The fixture's booked purchase accounts map onto the 13vx cost lines:

| Fixture GL | 13vx line |
|---|---|
| 4100 COGS, 4400 Supplies | materials (*aine- ja tarvikekäyttö*) |
| 4600 Logistics, 5400 Professional services | external services (*ulkopuoliset palvelut*) |
| 4500 Office, 5100 Facilities, 5200 Maintenance, 5300 Insurance, 6100 IT, 6200 Telecom | other operating costs (*liiketoiminnan muut kulut*) |
| 1600 capex | not a cost line; stays apart |

A tenant's trailing-twelve-month revenue is its trailing-twelve-month
booked purchases divided by (materials % + external services % + other
costs %) of its row. Monthly revenue follows the tenant's own purchase
seasonality, shifted one month later. Sales invoices are drawn to that
monthly total: counts scale with the tenant's size, amounts are lognormal,
and buyers are drawn from `corporate_entities.json`.

### 3. Payroll, as journal lines, not invoices

Personnel costs are not purchase invoices, so they are monthly payroll
journal entries. They total personnel % of the row times revenue, with
Finnish holiday pay (*lomaraha*) paid in June and July. These give the
spend view a second cost type besides AP.

### 4. Receipts and receivables

Each sales invoice gets a payment term: 14 days for SMEs, 30 for large
tenants (the article's typical SME terms and its international range).
Retail (G47) is paid on the day for most invoices, which models card sales
(about 3 days on average, per the article). The delay after the due date
is drawn so that the tenant's median days-to-collect lands near 27 days
overall. Professional services (M) are slower, about 45-60 days, per the
article's law-firm figure. A few percent of invoices stay open past 90
days. Receipts are bank lines matched to their sales invoices, as the
existing purchase-side bank lines are.

### 5. Budget

For the second fixture year only: each account's monthly budget is the
same month's actual a year earlier, times one planned change per tenant
and account group, drawn within ±10%. A controller sets a budget this way.
Variances arise from the data; none are planted. The first year has no
budget, and the page says so rather than inventing one.

### 6. Opening cash

The cash balance at 2024-05-01 is the row's financial assets % of turnover,
times the tenant's first-year revenue, minus the opening receivables. It
has a floor of one month's operating costs. From there cash is receipts
minus payments minus payroll, so burn and runway follow from the books.

### What follows by construction, and must be said on the page

EBITDA margin will land near the row's published `ebitda_pct`, because
revenue is derived from the same row's cost shares. That is calibration,
not a finding about the tenant. A tenant's margin can only move
month to month through its own purchase and sales timing. The page labels
margin as "from generated sales, calibrated to Statistics Finland's
industry figures".

### Revenue moves on its own (review note)

Revenue is not purchases ÷ a fixed share month by month, which would hold
margin flat and leave "why did margin move" only purchase-side answers.
Each year's total is anchored to that year's purchases. Inside the year,
revenue follows the industry's published turnover seasonality (StatFin
turnover indices klv/plv/rlv/tlv, unadjusted series 2022-2025, in
`data/sources/statfin_turnover_index.csv`) times the tenant's active
customers. About 15% of customers are lost and as many won each year.

### What the first run over the real fixture showed (2026-12-22)

- Yearly EBITDA equals the published row for all 255 tenants. Payroll takes
  the remainder (100 − purchases % − EBITDA %), because the published lines
  do not sum to 100 (other operating income, stock changes). The ADR's
  "personnel %" is therefore the residual, and the profile also records
  the published value.
- A year can be short. A tenant with no booked purchases in its last month
  has an 11-month second year. Payroll is spread over the months the year
  has. The first run missed by up to 3.37 pp until this was fixed (test
  `test_a_short_last_year_still_lands_on_the_published_margin`).
- Median days to collect is 27 across tenants (range 1-57).
- **Monthly margin swings with tenant size.** Median standard deviation of
  monthly EBITDA %: enterprise 7.8 pp, large 13.2, midmarket 20.4, small
  39.4; on a rolling three months 5.1, 7.7, 12.2 and 20.4. The swing comes
  from the existing purchase invoices: a small tenant books a few large
  invoices a month. Real books smooth this, because materials go through
  inventory and are expensed when used, not when bought. Tying revenue to
  materials purchases was tried and made it worse (median 61 pp): the
  fixture's purchase mix does not follow the industry rows. How the margin
  view should handle this (rolling three months, an inventory step in the
  P&L layer, or margin on larger tenants only) is a design decision for
  that view, not the generator.
- **Decided (CPO, 2026-12-22):** the margin view shows a **rolling 3-month
  margin**, labelled as such, with its range and the monthly figure on
  hover. Small tenants still swing about 20 pp on that basis, so a point
  alone would mislead. Margin is shown for every tenant, small ones
  included: they are the companies an "AI CFO" serves. Expensing materials
  on use (an inventory step) is the honest fix and gets its own ADR later.

### Reproducibility

The current generator seeds some streams with Python's `hash()`, which
changes per process (`PYTHONHASHSEED`). So the fixture cannot be rebuilt
byte-for-byte, which is why CI cannot regenerate it (ADR 0033 verification
notes). The new generator seeds every stream from a stable digest
(`hashlib.sha256` of the tenant id and the stream name). The existing
generator is not changed by this ADR.

### No planted truth

The demo data contains no planted effects. Root-cause tests use separate,
small test fixtures with a planted effect each, as ADR 0033's tests do.

## Aito usage

None new in the generator. The data is new: the CFO view gains margin,
cash and "vs budget", and `_relate` "why did margin move" runs over sales
invoices too (the same `$on` month pattern, ADR 0033). Each new query
shape is probed first, as before.

## Acceptance criteria

- For every tenant, generated trailing-twelve-month EBITDA % is within
  ±1.5 percentage points of its row's published value. A test checks
  this.
- Median days-to-collect is 20-35 days across all tenants. Retail tenants
  are under 7 days, and professional-services tenants are 40-65 days.
- Every source figure the generator uses is read from
  `data/sources/statfin_13vx_financial_statements.csv` or a named constant
  citing the Asiakastieto article. No unexplained number lives in the
  generator.
- Running the generator twice gives identical output.
- The CFO page names the industry row each tenant's figures come from.

## Out of scope

- Changing the existing purchase fixture.
- Consolidation across a group of tenants. There is no group structure in
  the source data; it needs its own design.
- VAT returns, taxes, depreciation and the balance sheet beyond cash and
  receivables.
- Loading into shared Aito, which is Antti's call.

# 0033. A CFO spend view per tenant: where spend is heading, why it moved, and what is at stake

**Date:** 2026-12-22
**Status:** proposed

## Context

The demo covers accounts-payable operations: coding, approval, matching,
anomalies. A CFO office works one level up. Each month it asks how big a
number is, where it is heading, why it moved, which lines are behind it,
and what doing something is worth against doing nothing. Most reporting
tools stop at the trend. The value is in *why* and *what is at stake*,
and that is where Aito's `_relate` and `$why` add something a sum cannot.

The audiences are FP&A / consolidation developers and an "AI CFO" for
small companies. Both need the same report to work for every client
company, not one hand-tuned tenant.

**What the data supports.** The fixture holds purchase invoices only:
128,000 rows, 255 tenants, 2024-05-01 to 2026-04-30, plus the bank
payments matched to them. There is no revenue, no receivables, no budget
and no cash balance. A view built on it today is a **spend** view, and it
says so. Calling it a P&L would claim revenue that does not exist.

## Decision

One page, `/cfo`, for the selected tenant and month. Five steps, top down.
Each step labels what kind of answer it is.

1. **The number.** The month's operating spend, compared with the month
   before and with the same month a year earlier. It is a plain sum and
   is labelled as one. Account 1600 (capitalised equipment and software)
   is a balance-sheet account. It is kept out of spend and shown on its
   own line as capex.
2. **Where it is heading.** Next three months as a range. It is an
   arithmetic seasonal-naive range: the same month last year, scaled by
   the recent trend, with the spread of the tenant's own month-to-month
   errors. It is labelled "arithmetic, from your own history" and is
   **not** presented as an Aito prediction.
3. **Why it moved.** Two columns side by side, never merged:
   - **Euros** (ranks the drivers): the exact change, split by account,
     vendor and cost centre. The rows add up to the total change.
   - **Unusual for this tenant** (Aito `_relate`): how much more often a
     vendor, category or cost centre appears in this month than in the
     tenant's other months, as a lift. `_relate` measures rows, not
     euros. A driver can be large in euros and ordinary in lift (a
     regular vendor billing more), or unusual in lift and small in euros
     (a new vendor's first invoice). Both are worth seeing, and the page
     says which column ranks.
   - A lift from a handful of rows is noise: one new invoice in a month of
     five would read as a dramatic driver. The lift is shown only when the
     tenant has **at least 20 invoices in that month**, so a single
     invoice is at most 5% of it. Otherwise the column reads "too few
     invoices to say". In the fixture the median tenant has 6 invoices a
     month and 20% of tenant-months reach 20. So small tenants mostly get
     the euro column alone, which is the honest answer for them.
4. **The lines behind it.** Clicking a driver lists its invoices for the
   month. The anomaly view is reused, so each flagged line carries its
   `$why`. A line a person has corrected shows the correction and no
   `$why`: an explanation is never carried across an override.
5. **What is at stake.** The euros in lines the existing checks flag
   (anomalies, likely duplicates, a recurring vendor's price rising).
   It is shown as "at stake if nobody looks", not as savings.

An optional sixth panel, *what an assistant would do*, maps each flagged
line to act / propose / ask a person / stay quiet. It uses the
confidence thresholds the demo already has. New thresholds are a product
decision and are out of scope here.

The page works for every tenant from the existing tenant switcher. It
needs no per-tenant setup.

## Aito usage

- `_relate` for step 3, scoped to the tenant with the `$on` proposition
  already in the cheatsheet: `"where": {"$on": [{<this month>},
  {"customer_id": T}]}`, relating `vendor`, `category` and `cost_centre`.
  The lift is then "in this month, given this tenant", not against every
  tenant's base rate.
- How "this month" is written is **not yet verified**. It is either a
  range on `invoice_date` (`$gte` / `$lt` on the stored type) or a new
  `period` field (`YYYY-MM`). A new field changes the `invoices` schema,
  which means a shared re-upload, and that is Antti's call. So the range
  form is tried first. Both are probed before anything is built on them
  (prime directive 3). The probe runs in GitHub Actions against the
  public Aito image as a service container: manual trigger, loopback
  only, synthetic rows only, no secrets. It copies the pattern of
  aito-shopify's `probe-in-operator.yml`.
- `$why` for step 4 comes from the existing anomaly service, unchanged.
- Steps 1, 2 and the euro column of step 3 are plain arithmetic over the
  tenant's own invoices and use no Aito query. That is deliberate: a sum
  should be exact, and dressing it as a prediction would mislead.

## Acceptance criteria

- A user can pick a tenant and a month and see its operating spend,
  against last month and the same month last year. Capex is shown apart.
- The forecast shows a range and says it is arithmetic.
- "Why it moved" lists drivers whose euro changes add up to the total
  change. Next to each is its `_relate` lift, or "not unusual".
- For a tenant-month with fewer than 20 invoices, the lift column reads
  "too few invoices to say" rather than a number.
- Clicking a driver shows its invoices. Flagged lines carry `$why`, and
  overridden lines do not.
- "At stake" shows a euro amount and the lines it comes from.
- The same page works unchanged for a small and an enterprise tenant.
- With a planted effect in a **test** fixture (one vendor's spend doubled
  in one month), the vendor is the top euro driver and has lift above 1.
  Planted effects exist only in tests and are never in the demo data.

## Step 2: the books beyond spend (designed now, built after the yes)

Margin, burn and runway, receivables days and "vs budget" need data the
fixture does not have. The design adds three things, generated
realistically from each tenant's size and industry:

- **Sales invoices and receipts.** Revenue in proportion to spend, with
  industry margins, seasonality and payment-delay distributions. Receipts
  are bank lines matched to the sales invoices.
- **A monthly budget per account.** It is set the way a controller would
  set it: last year's actuals plus a planned change, so actual-vs-budget
  variances arise naturally rather than being planted.
- **An opening cash balance** per tenant, so cash and runway follow from
  receipts minus payments.

Loading these into the shared instance needs Antti's yes. Until then the
page shows spend only and names what it does not cover.

Consolidation across a group of tenants (summing entities and removing
intercompany lines) needs a parent/child structure. The tenants'
source data (`corporate_entities.json`) has no group field, so
consolidation is also step 2.

## Demo impact

A new step in `docs/demo-script.md` after Anomaly Detection: *CFO view*.
The step picks a tenant, reads the number, opens "why it moved", clicks
the top driver and ends on "at stake". The existing steps are unchanged.

## Out of scope

- P&L, margin, cash, runway, receivables days, budget and consolidation
  until step 2's data exists (above).
- A "document type" driver: the fixture has no such field, and inventing
  one only for this page would be unrealistic.
- New confidence thresholds for the assistant panel.
- Showing any planted effect as truth.

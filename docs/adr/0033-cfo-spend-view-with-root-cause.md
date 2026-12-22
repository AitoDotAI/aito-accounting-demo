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

**Booked invoices only.** About 12% of the fixture's invoices are not
yet coded (`routed: false`), and the generator dates all of them in the
last 45 days. Counted as spend, they make March and April 2026 look two
to three times higher for every tenant. That spike is an artefact of the
data, not a business effect. In real books an invoice waiting for coding
is not booked to an account yet. So the view counts booked invoices, and
names the pending ones separately ("629 invoices are waiting for
coding"). The `_relate` scope does the same.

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
   - **Unusual for this tenant** (Aito `_relate`): how much more often an
     account, vendor or cost centre appears in this month than in the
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
     **Decided by Antti, 2026-12-22** (relayed by the CPO session): the
     20-invoice floor stands.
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
decision and are out of scope here. As built (`src/assistant_modes.py`):

- **act:** an account mismatch where Aito's expected account is at or
  above Form Fill's GL auto-fill bar (0.85);
- **propose:** the same between Invoice Processing's review bar (0.50) and
  0.85;
- **person:** likely duplicates, and flags that are not about the account;
- **quiet:** under 0.50, and lines a person has corrected.

The page shows the bars from the payload and each line's reason on hover. **Decided by Antti, 2026-12-22** (relayed by the CPO
session): reading the existing 0.85 and 0.50 bars as the act and propose
levels stands.

The page works for every tenant from the existing tenant switcher. It
needs no per-tenant setup.

## Aito usage

- `_relate` for step 3, with the `$on` proposition "this month GIVEN
  this tenant's booked invoices": `"where": {"$on": [{"invoice_date":
  {"$gte": "2026-03-01", "$lt": "2026-04-01"}}, {"customer_id": T,
  "routed": true}]}`, relating `gl_code`, `vendor` and `cost_centre` (the
  same fields the euros are split by). The lift is then measured against
  the tenant's own other months, not against every tenant's base rate.
- Verified before building, on the public Aito image (v2.12.0 as on
  shared, and v2.13.3) in a manual GitHub Actions job with synthetic rows
  (`.github/workflows/probe-relate-month.yml`, runs 51040109324 and
  51041807112). The String date range selects exactly the month, so no
  `period` column and no shared re-upload are needed. A vendor new in the
  tenant's month gets lift 9.2. Two forms read it as ordinary: the tenant
  as plain `where` evidence gives 1.4, and leaving unbooked rows in the
  scope gives 3.5. The pattern is in the cheatsheet.
- The lift column is shown on the **v2 API only**. On v1 the same `$on`
  body returned counts that do not describe the month (run 51042679462).
  On the v1 path, which is production's default, the column says "needs
  the Aito v2 API", and the euros are unchanged.
- `$why` for step 4 comes from the anomaly service's GL prediction. The
  flag now keeps that `$why`, with the value and probability it explains,
  instead of dropping it after scoring.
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

# Plan: the CFO view for a multi-country group

**Status:** Antti said yes to the four decisions below on 23.12.2026, in
chat (relayed by the CRO session). In the same exchange he asked for the
revenue side as well as the expense side; that is folded in below, and he
said yes to the two decisions it added (5 and 6) the same day.
**Internal, synthetic data only.** No customer or prospect names or
figures appear in the repo, the page or the demo.

## The story it tells

A consolidation product already turns each subsidiary's books into one
group P&L. Its users then ask why the group number moved, and what to do
about it. Aito works **on top of the consolidated books**: it explains
them and prices one action in euros, on both sides of the P&L: what was
spent, and what was sold. It does not consolidate, and the
page never says it replaces consolidation.

The month-end questions, in the order the page answers them:

1. Which entity or country moved the group's spend, revenue or margin,
   and by how much?
2. Which entity is unusual this month, and in what: a cost running above
   its own normal, or a revenue line running below it?
3. Which intercompany pair does not net to zero, and why?
4. How much of the change is exchange rates, and how much is volume, for
   costs and for sales?
5. What is one thing to do now, and what is it worth in euros?

## The demo group

The group extends ADR 0037 and #110, which already have a Swedish parent
(BAS chart, SEK), a Swiss subsidiary (Swiss SME chart, CHF) and ECB
reference rates (`data/sources/ecb_reference_rates.csv`). This plan adds:

- a **US** entity in USD, the next market of the target audience;
- a **German** entity in EUR;

for 4–6 entities in all.

**Revenue data.** Each entity's books already have `sales_invoices`
(buyer, date, amount; ADR 0034/0035), so revenue by entity and by buyer
exists today. There is no product line or customer segment field, so
"which line of business fell" cannot be asked yet. Decision 6 is whether
to add one to the generator; its assumptions would be listed in the model,
as `SHARED_SERVICES` is. ADR 0037's rule holds: an entity's chart enters
the generator only once its source is verified. If the US or German chart
cannot be verified, that entity is left out and the page says so.

## What the page adds, at `/cfo/group`

The single-company `/cfo` stays as it is, because a 20.1 workshop uses it.
An e2e test pins that.

| # | Answer | How | Reuses `aito_why` |
|---|---|---|---|
| 1 | **Drivers by entity and country**, then by group account within an entity, for costs and for revenue | The group change in EUR, split exactly to the cent: one row per entity, and one level deeper per account (costs) or per buyer, or segment if decision 6 adds it (revenue) | `split_change` (by `entity`, `country`, `group_account`, and the revenue field) |
| 2a | **Unusual costs this month, per entity** | `_relate` lift with the entity as the `$on` population, so each entity is measured against its own months. The 20-row floor applies per entity. | `unusual_this_month` |
| 2b | **Revenue below its own normal, per entity** | Lift ranks what is over-represented in the month; a revenue line that fell is under-represented or absent, which lift does not surface. So each entity's revenue line is compared with its own `seasonal_range`, and the page shows the lines below the range's low end. | `seasonal_range` |
| 3 | **Why this pair does not net to zero** | The intercompany differences grouped by country pair, each with its reason (timing, amount, rate date, type) and the lines behind it. It builds on ADR 0036's measured hybrid and #128's per-reference sums. | none: the schema is the app's own |
| 4 | **FX versus volume**, for costs and for sales | Change in EUR = volume (the local-currency change at last month's rate) + FX (this month's local amount × the rate change). The split is exact, with the ECB rate and date named. The same arithmetic applies to both sides. | new: `split_fx`, generic arithmetic |
| 5 | **Account mapping suggestions** (ADR 0037 §1), expense and revenue accounts | `_predict` of the group account for each local account, with `$p` and `$why`; below a gate, a person decides. The gate is set by a pre-registered measurement. | none |
| 6 | **One decision in euros** | One action, the KPI it moves, and its EUR value as a range. The lead example moves spend: "The DE entity's logistics spend is unusual this month (rows 1–2): €X above its own normal range. Review those lines." Here the value is the excess over the entity's own range. A revenue example: "The US entity's sales to segment B are below their own normal range this month: €X under the low end. Follow up those accounts." How that shortfall is valued is decision 5. A third example concerns close hygiene: "Clear the CH–SE intercompany differences before close." Every cost value is a sum of the lines behind the action, weighted by their `$p` where Aito flagged them. It is never a guess. | uses 1–3, `seasonal_range` |

Lower priority, and not in this plan: budget and cash.

## Decided (Antti, 23.12.2026)

1. **The entity set:** add US and DE once their charts are verified.
2. **How the decision card values a cost action:** the point is
   Σ(amount × $p) over the flagged lines, and the range runs from the
   lines at or above the gate to all flagged lines.
3. **The mapping gate:** pre-registered and measured before the screen
   shows a number, as for intercompany matching (#124/#126). Revenue
   accounts are mapped too, so the pre-registration covers both kinds of
   account; the rule itself does not change.
4. **`split_fx` in `aito_why`:** added the same way as #134 and #141. It
   serves sales as well as costs, unchanged.

The revenue side changes none of these. Decision 2 values flagged lines,
though, and a revenue shortfall has no lines to flag: it is money that did
not arrive. So it needs a valuation of its own, which is decision 5.

Decisions 5 and 6, also on 23.12.2026 (relayed by the CRO session):

5. **How the card values a revenue action:** the shortfall is the
   entity's revenue line against its own `seasonal_range`. The point is
   (range point − actual), and the range runs from (range low end −
   actual) to that point. The card shows it as **margin**, not revenue:
   the shortfall × the line's gross margin rate.
6. **A revenue dimension in the fixture:** a product line field is added
   to the generated sales invoices. It is synthetic, and its assumptions
   are listed in the model, as `SHARED_SERVICES` is.

### The cost basis behind margin per product line

The generator has no cost per product line yet: an entity's materials are
expensed per month as a whole (`inventory.materials_expensed`, ADR 0035).
The plan produces it the way a company with standard costing would:

- Each product line gets a standard materials cost ratio, listed in the
  model as an assumption.
- Each month's materials expense is split across the lines in proportion
  to (line sales × its standard ratio), to the cent, so the lines sum
  exactly to the month's existing materials expense.
- A line's gross margin rate is (line sales − line materials used) / line
  sales over the trailing twelve months, and that rate values the
  shortfall on the card.
- An entity with no materials (a service business) has no materials to
  split. Its card shows the line's contribution after its share of
  payroll, and it says which basis it used.
- The product line draws from its own random stream, so every existing
  row, total and the single-company margin card stay identical. A test
  checks this by hash.

## Order and dates

1. Antti's OK on the plan: given 23.12 for all six decisions.
2. The product line field, the cost basis per line and their tests,
   including the hash check that nothing existing changed: about two days
   (one for the field, one for the cost basis).
3. Drivers on both sides and the per-entity unusual costs and revenue
   (rows 1, 2a, 2b): about three days (was two).
4. Pair differences and FX versus volume on both sides (rows 3–4): about
   three and a half days (was three).
5. Mapping measurement on expense and revenue accounts, then its screen
   (row 5), and the decision card with a cost and a revenue example
   (row 6): about five days (was four).
6. In all about 13.5 working days (was 9). From Mon 4.1, with Tue 6.1 a
   holiday, that ends around Fri 22.1, so **usable by Fri 29.1 still
   holds**, with about five working days of margin. The single-company
   `/cfo` workshop on 20.1 falls inside that window and takes priority.
   Each step is its own PR, test-first, with the adversary pass.

## Out of scope

- Consolidating books: the product it sits on does that.
- Real customer data.
- Budget, cash and forecasting per entity (revenue is in scope; a
  revenue forecast is not). `seasonal_range` already
  covers forecasting if that is wanted later.
- Any accuracy figure that has not been measured on this demo's data.

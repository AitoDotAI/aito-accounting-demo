# Plan: the CFO view for a multi-country group

**Status:** plan for Antti's OK (23.12.2026). No code until he gives it.
**Internal, synthetic data only.** No customer or prospect names or
figures appear in the repo, the page or the demo.

## The story it tells

A consolidation product already turns each subsidiary's books into one
group P&L. Its users then ask why the group number moved, and what to do
about it. Aito works **on top of the consolidated books**: it explains
them and prices one action in euros. It does not consolidate, and the
page never says it replaces consolidation.

The month-end questions, in the order the page answers them:

1. Which entity or country moved the group's spend or margin, and by how
   much?
2. Which entity is unusual this month, and in what?
3. Which intercompany pair does not net to zero, and why?
4. How much of the change is exchange rates, and how much is volume?
5. What is one thing to do now, and what is it worth in euros?

## The demo group

The group extends ADR 0037 and #110, which already have a Swedish parent
(BAS chart, SEK), a Swiss subsidiary (Swiss SME chart, CHF) and ECB
reference rates (`data/sources/ecb_reference_rates.csv`). This plan adds:

- a **US** entity in USD, the next market of the target audience;
- a **German** entity in EUR;

for 4–6 entities in all. ADR 0037's rule holds: an entity's chart enters
the generator only once its source is verified. If the US or German chart
cannot be verified, that entity is left out and the page says so.

## What the page adds, at `/cfo/group`

The single-company `/cfo` stays as it is, because a 20.1 workshop uses it.
An e2e test pins that.

| # | Answer | How | Reuses `aito_why` |
|---|---|---|---|
| 1 | **Drivers by entity and country**, then by group account within an entity | The group change in EUR, split exactly to the cent: one row per entity, and one level deeper per account | `split_change` (by `entity`, `country`, `group_account`) |
| 2 | **Unusual this month, per entity** | `_relate` lift with the entity as the `$on` population, so each entity is measured against its own months. The 20-row floor applies per entity. | `unusual_this_month` |
| 3 | **Why this pair does not net to zero** | The intercompany differences grouped by country pair, each with its reason (timing, amount, rate date, type) and the lines behind it. It builds on ADR 0036's measured hybrid and #128's per-reference sums. | none: the schema is the app's own |
| 4 | **FX versus volume** | Change in EUR = volume (the local-currency change at last month's rate) + FX (this month's local amount × the rate change). The split is exact, with the ECB rate and date named. | new: `split_fx`, generic arithmetic |
| 5 | **Account mapping suggestions** (ADR 0037 §1) | `_predict` of the group account for each local account, with `$p` and `$why`; below a gate, a person decides. The gate is set by a pre-registered measurement. | none |
| 6 | **One decision in euros** | One action, the KPI it moves, and its EUR value as a range. The lead example moves spend: "The DE entity's logistics spend is unusual this month (rows 1–2): €X above its own normal range. Review those lines." Here the value is the excess over the entity's own range. A second example concerns close hygiene: "Clear the CH–SE intercompany differences before close." Every value is a sum of the lines behind the action, weighted by their `$p` where Aito flagged them. It is never a guess. | uses 1–3, `seasonal_range` |

Lower priority, and not in this plan: budget and cash.

## What has to be decided (Antti)

1. **The entity set:** whether to add US and DE once their charts are
   verified, or to stay with SE and CH plus one more.
2. **How the decision card values an action:** for example, the point is
   Σ(amount × $p) over the flagged lines, and the range runs from the
   lines at or above the gate to all flagged lines. This is prediction
   semantics, so it is his call.
3. **The mapping gate:** pre-registered and measured before the screen
   shows a number, as for intercompany matching (#124/#126).
4. **`split_fx` in `aito_why`:** it is generic arithmetic that another
   demo can reuse, and it would be added the same way as #134 and #141.

## Order and dates

1. Antti's OK on this plan, early January.
2. Drivers and per-entity lift (rows 1–2): mostly reuse, about two days.
3. Pair differences and FX versus volume (rows 3–4): about three days.
4. Mapping measurement, then its screen (row 5), and the decision card
   (row 6): about four days.
5. Usable by Fri 29.1 for a review on Tue 2.2. Each step is its own PR,
   test-first, with the adversary pass.

## Out of scope

- Consolidating books: the product it sits on does that.
- Real customer data.
- Budget, cash and forecasting per entity. `seasonal_range` already
  covers forecasting if that is wanted later.
- Any accuracy figure that has not been measured on this demo's data.

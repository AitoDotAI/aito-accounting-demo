# 0036. Consolidation: groups of tenants, intercompany lines, and their elimination

**Date:** 2026-12-22
**Status:** accepted (design, 2026-12-22); generator built behind tests,
loaded nowhere. Loading needs ADR 0034's books in Aito, which is Antti's call.

## Context

FP&A and consolidation teams (the Awanto workshop audience) report a group,
not a company. The group's P&L is its members' P&Ls summed, less what the
members sold to each other. What they spend their month-end on is the part
that does not eliminate cleanly: an intercompany sale booked by the seller
in March and by the buyer in April, or a fee invoiced for one amount and
booked for another.

The fixture has no groups. The tenants' source records
(`corporate_entities.json`) carry no group field. Two facts make a
realistic structure possible:

- **The names already fall into families.** The 255 tenant names start
  with 47 distinct words ("Tähti Group Oy", "Tähti Chemicals Oyj", "Tähti
  Medical Holding Oy", …). 43 families have a member whose name says
  Group, Holding or Holdings.
- **A published figure says how much sits in groups.** Statistics Finland,
  *Konserniyritykset (oikeudellinen yksikkö)*, StatFin table **13w9**,
  2024 (extract and query in `data/sources/statfin_13w9_*`): group members
  are **3.7% of Finnish companies but 75.5% of turnover** and 61.1% of
  staff. Manufacturing is 8.9% and 91.3%, construction 2.6% and 53.2%.

## Decision

### 1. Groups from name families

- A **group** is a name family with a Group/Holding/Holdings member. Its
  **parent** is that member (the largest by spend if there are several).
  Its **subsidiaries** are the family's other members, owned 100% (full
  consolidation). There are no minority interests.
- Families are taken in order of total size until the grouped tenants
  hold the published share of turnover. Measured on the fixture (spend as
  the size proxy, revenue derives from it per ADR 0034): **16 families,
  113 tenants, 75.5% of spend**. The largest is *Tornio*: 5 members,
  including the enterprise CUST-0000, with parent CUST-0004 *Tornio
  Insurance Group Oy*.

**Decided (CPO, 2026-12-22): match the turnover share,** because turnover
is what a CFO feels in a consolidated report. The count is stated plainly
wherever groups appear: "44% of demo tenants belong to a group, because
the demo over-represents larger companies; by turnover the share matches
StatFin 13w9." (Matching the count share instead would take only the
largest member or two of each family, giving fewer, top-heavy groups and a
turnover share well below 75%.)

### 2. Intercompany transactions, generated in pairs

Each intercompany transaction is two lines: a sale in the seller's books
and a purchase in the buyer's, carrying the partner's business id and a
shared intercompany reference. They go in new tables
(`intercompany_sales`, `intercompany_purchases`), so the existing
purchase fixture is unchanged.

- **Management fees.** The parent charges each subsidiary monthly. The
  OECD Transfer Pricing Guidelines (chapter VII, simplified approach for
  low value-adding intra-group services) set a 5% mark-up on cost. The
  fee's size relative to the subsidiary has no published Finnish figure,
  so it is a stated assumption: 1% of the subsidiary's revenue, plus the
  5% mark-up. It is named in the generator as an assumption, not a source.
- **Intra-group goods.** In families with a manufacturing member (row C)
  and a trade member (G), the manufacturer sells to the trader at cost
  plus the same 5%. The volume is a stated share (10%) of the trader's
  materials purchases, also an assumption.

The buyer books each line after the seller, with a lag of 0-10 days drawn
per line. Lines issued in a month's last days therefore land in the next
month on the buyer's side: the cut-off difference consolidation teams
reconcile. A small share (assumption: 2%) is booked for a different amount
(a corrected invoice not yet matched). These are not planted findings.
Each comes from a stated, ordinary process, and a test fixture plants a
single known mismatch to verify that the view finds it.

### 3. Elimination

- **Consolidated P&L for a month** = the sum of the members' P&Ls (ADR
  0034/0035), less intercompany sales, less the matching intercompany
  purchases. Pairs match on the shared intercompany reference.
- **Intercompany receivables and payables** eliminate against each other
  the same way.
- **An unmatched or unequal pair at month end** is not forced to zero. It
  is listed as an **elimination difference**, with both sides, the amount
  and the likely reason (timing: the buyer's booking date is after month
  end; amount: the two sides differ). That list is the consolidation
  team's real work. In the CFO view it belongs under "at stake".
- **Matching without a shared reference** (what real intercompany data
  often lacks) is where Aito helps, as in payment matching: `_predict` the
  partner line from counterparty, amount and date. **Next after the
  generator (CPO, 2026-12-22):** a probe on synthetic pairs reporting the
  match rate and a mismatch reason per pair, before anything is built on
  it (prime directive 3).

### 4. The CFO view

A group can be picked as well as a tenant. The page then shows the group's
consolidated spend and margin. "Why it moved" is split by member entity
(euros, the same exact-sum rule as ADR 0033) with eliminations as their
own line, and the elimination differences are listed with their two sides.

## As built (2026-12-22)

`data/groups_model.py` (groups, intercompany pairs, `ASSUMPTIONS`),
`src/consolidation.py` (elimination), `data/generate_groups.py` (the run).
Over the real fixture: 16 groups hold 75.5% of spend (StatFin 13w9 75.5%),
and 113 of 255 tenants (44%) belong to one. There are 2,376 intercompany
pairs: 2,328 management fees, and 48 goods lines in the two groups that
have both a manufacturing and a trading member (Ylä, Itä). Consolidating
every group-month gives 503 timing differences and 44 amount differences
(1.9% of lines, against the 2% assumption). Elimination removes exactly
what both sides booked in every group-month.

## Lines without a shared reference (2026-12-22)

About a third of intercompany purchases (`ASSUMPTIONS["unreferenced_share"]`,
an assumption) are booked by the buyer with only its own clerk text, the
amount and the date. `src/ic_matching.py` pairs them with the hybrid that
was pre-registered and measured (`docs/notes/ic-matching-result-2.md`).
The rule proposes the seller's line, and Aito's `_predict is_match` on the
labelled `ic_pairs` table scores it. At **0.80** or above the pair is
matched automatically and eliminated like a referenced one. Below that it
is listed as "needs a person", with the likeliest line and how it differs.
A test checks that the app's rule and features are the measured ones on
the probe's own data.

On the real fixture, 704 of 2,376 purchases (29.6%) carry no reference,
and the training table has 3,907 pairs. How many of the 704 the hybrid
matches automatically is not measured here: that needs an engine with this
data.

**Pending Antti:** 0.80 is a **new** product threshold, the one measured in
result 2 (198/198 correct above it on synthetic data). It is not one of
the demo's existing bars. Antti's 22.12 "Ok" covered the 0.85/0.50 mapping
and the 20-invoice floor, not this. The CPO is putting it to him.

**One sale, one purchase.** Matching runs over every unreferenced purchase,
not month by month. Pairs are assigned greedily: the highest score first,
ties by the closest date. A purchase whose likeliest sale is already taken
goes to a person ("sale already matched"); that covers a split lot's
second half and a sale matched in an earlier month. A seller line whose
buyer-side candidate is with a person is listed as "pending a person's
match" in its month, not as unbooked. The measured arm 3 had no such
constraint. The constraint can only move pairs from automatic to a person,
so it cannot lower the measured precision.

## Aito usage

None in this design. The follow-up (matching intercompany pairs without a
reference) would use `_predict` on a linked column, probed first.

## Acceptance criteria

- Every group's consolidated revenue equals the members' revenue less
  matched intercompany sales, to the cent. A test checks this.
- With every pair matched and booked in the same month, elimination
  differences are zero. A test fixture with one planted late booking shows
  exactly that pair, as a timing difference.
- The grouped tenants' share of spend is within 2 points of the published
  75.5%, and the resulting share of tenants is stated.
- Every assumption without a published source (fee size, goods volume,
  booking lag, amount-mismatch share) is a named constant marked
  "assumption" in the generator and listed in this ADR.

## Out of scope

- Minority interests, foreign currency, goodwill and acquisitions during
  the year.
- Intercompany loans, interest and dividends.
- Groups that cross name families, and multi-level groups (a subsidiary
  owning a subsidiary).
- Loading into shared Aito (Antti's call).

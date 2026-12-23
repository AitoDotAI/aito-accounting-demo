# Pre-registration: the merged intercompany hybrid on the demo fixture

**Registered:** 2026-12-23, before the measuring script is written and
before any run. Antti approved the run in session on 23.12.2026: a local
engine, loopback only, in a hold the CPO books, stopped by its id.

**Internal, synthetic data only. Any figure used outside the repo (deck,
mail, page) needs Antti's OK.**

## Question

The consolidation view (#97, merged as 41790b3) pairs every intercompany
purchase that has no shared reference. A rule proposes the seller's line,
and Aito's `_predict is_match` on `ic_pairs` scores the pair. At
`AUTO_MATCH_P` = 0.80 or above the pair is matched automatically; below
it, a person decides. Antti set 0.80 as the gate on 23.12.2026.

#97 never measured this on the demo's own fixture. Its gate rests on
`ic-matching-result-2.md` (run 51055988598), which used the probe's
generator. This run asks two things of the fixture the demo will show:

1. What share of the unreferenced purchases does the hybrid match
   automatically?
2. How many of those automatic matches are right?

## Data

- The fixture, generated locally, unedited: `data/generate_books.py`, then
  `data/generate_groups.py`, at the commit that adds the measuring script.
  Both are seeded by hashes, so the output is fixed.
- **Expected counts**, from #97's description: 2,376 intercompany
  purchases, of which 704 are unreferenced, and 3,907 `ic_pairs` training
  rows. If any count differs, the run stops. The difference is recorded as
  a dated amendment before anything is scored.
- **Truth:** `true_reference` on each purchase. The generator keeps it for
  measuring, and the app never reads it.
- **Train and test are disjoint by construction.** `ic_pairs` is built
  only from referenced purchases (`groups_model.ic_pairs_table`). Every
  purchase scored here is unreferenced.
- `ic_pairs` holds pair features only (amount difference, lag, same kind,
  name overlap) and no tenant field. The table pools all groups, as the
  app's does. That is how the merged code works, not a choice made here.

## Engine

`ghcr.io/aitohq/aito:v2.14.0`, the version shared runs, as a throwaway
container on `127.0.0.1`. Only `ic_pairs` is loaded: the app's only Aito
call in this path is `_predict is_match` on that table. The run checks
`holds.py` and the power rule at start, inside the CPO's booked hold.

## Procedure: the app's own path, per group

For each group in `groups.json`, the same steps `src/cfo_group.build_ic_view`
takes:

1. Find the claimed references (those of the referenced purchases).
2. Take the open sales: every sale not claimed.
3. Take the unreferenced purchases.
4. Call `src.ic_matching.match_unreferenced(client, unreferenced,
   open_sales, names)`. It is imported, not copied.

A purchase counts as **right** when `proposed == true_reference`. Nothing
is tuned: one run, the gate fixed at 0.80, the code as merged.

## What is reported

All of it is descriptive:

- **Auto-rate:** auto-matched purchases over the 704, with a Wilson 95%
  interval.
- **Auto precision:** right auto matches over all auto matches, with a
  Wilson 95% interval.
- **Rule top-1:** the share of the 704 where the rule's proposal is right,
  whatever the gate decides. This is the baseline the gate filters.
- **Wrong proposals:** how many the gate held back (sent to a person) and
  how many it let through. Every one it let through is listed with its
  features, `$p` and the true sale.
- **The person queue:** its size, and how many purchases fall under each
  reason ("no open sale in 60 days", "sale already matched", amount,
  timing).

## How it is read, stated now

- **"The gate is safe on the demo's data"** holds only if the auto
  matches contain no wrong pair, or the Wilson lower bound of auto
  precision is at least 95%. Otherwise the result note says the gate let
  wrong pairs through, lists them, and the view's wording goes back to
  Antti.
- The auto-rate is reported as it falls. There is no bar for it: a low
  rate means more pairs go to a person, not a wrong answer.
- The figures describe this synthetic fixture only. They are not compared
  with result 2 as if the two were one population.

## Out of scope

- Changing the gate, the rule or the features. A finding that one should
  change goes to Antti, with this run as evidence.
- Tenant-isolated training. `ic_pairs` has no tenant field, so isolating
  it would mean changing what the app does.
- Cross-currency groups (#110/#114). `data/groups_model.py` has no
  currency field, so every amount here is in one currency.

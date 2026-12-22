# Pre-registration 3: three Aito query shapes for COA mapping, registered together

**Registered:** 2026-12-22, before any code for this run exists and before
any Aito answer on its data. It follows `coa-mapping-result-2.md` (run
51092648509): with sub-account numbers that no longer carry the answer, the
BM25 name rule (B2) beat Aito (94.7% against 84.9-86.2% on customised
accounts), because Aito followed `account_number` where it misled. That
result and its registration are not edited.

**Guards against forking paths** (CPO, 22.12): all candidate shapes are
registered here at once, a multiple-comparison correction is fixed now, the
data is a fresh draw (not the data that showed the problem), and every arm
is reported, losers included.

## Data: a fresh draw

- **Generator:** `data/charts_model.py` with `numbering="drift"` and
  `seed="prereg3-2026-12-22"`. 30 entities per system; entities 00-14 are
  held out as the test, 15-29 are the history.
- **Measured before registering** (data only, no answers):
  - 1,263 history rows; 1,253 test accounts, of which **168 are
    customised**.
  - 83 of the customised accounts have a name new to the history.
  - **17** have a number the history uses for a different group line.

## Arms

All three Aito arms query the table `coa_history` (columns as in the first
registration), loaded with the history and optimised. Each asks
`"predict": "group_account", "select": ["$p", "$value"], "limit": 30`,
which covers all 29 group lines.

- **A1, no number.** `where`: `system`, `country`, `class_digit`, `group2`,
  `name`, `normal_balance`. **No `account_number`.**
- **A2, no number plus `$knn` on the name.** A1's `where` plus
  `"$knn": {"near": {"name": <the account's name>}, "k": 5, "weight": 0.5}`.
  This is the clause and setting our ERP line-matching benchmark measured
  (aito-core `api-docs/content/benchmarks-line-matching.md`; available
  since v2.11.9). It is built on A1 rather than the numbered query, because
  result 2 showed the number misleads. If the engine refuses this query,
  the arm is reported as "not runnable", with the error.
- **A3, BM25 proposes, Aito re-ranks.** B2's top-5 group lines are the
  candidates. The prediction is the candidate with the highest A1 `$p`
  (from A1's full ranking), ties by B2's order. If no candidate appears in
  A1's hits, B2's top-1 is the answer. The top-1 `$p` is A1's `$p` for the
  chosen line (0 if absent).

**Baselines, unchanged code:** B1 (two-digit rule) and B2 (BM25 name rule)
from `scripts/probe_coa_mapping.py`.

## Measures

For every arm (A1, A2, A3, B1, B2), top-1 and top-3, each with a Wilson
95% interval:

- customised accounts (**primary**);
- novel-name customised accounts;
- the **17 accounts whose number misleads, as their own row**;
- base accounts;
- each of the above by system.

Also, for each Aito arm: calibration bins (0-0.5, 0.5-0.8, 0.8-0.95,
0.95-1) on the customised accounts, and every failure on them.

## Decision rules, fixed now

- **Six primary comparisons,** on the customised accounts, each by exact
  McNemar: A1, A2 and A3 against B1, and against B2.
- **Correction:** Holm-Bonferroni across the six, family-wise α = 0.05.
- **An Aito arm beats a baseline** only if its top-1 is at least 5 points
  higher **and** its Holm-adjusted p < 0.05, **on both engine versions**.
- **The demo may say "maps better than a name-matching rule"** only if
  some Aito arm beats **B2** this way.
- **A threshold may be proposed to Antti** only for an arm that beats B2,
  and only for a `$p` bin with at least 30 customised accounts and a hit
  rate of at least 95%.
- **Otherwise** the demo stays as decided: suggestions with `$p` and
  `$why`, and low-`$p` names for a person. No claim.

## Run discipline

One run, on ghcr.io/aitohq/aito v2.12.0 and v2.13.3, from the commit that
follows this note. Anything that goes wrong is a dated amendment here, and
the rules stay. Every arm is published whichever way it goes.

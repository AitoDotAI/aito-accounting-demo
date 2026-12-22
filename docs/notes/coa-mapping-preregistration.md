# Pre-registration: mapping entity accounts to the group chart (ADR 0037)

**Registered:** 2026-12-22, before the probe, the baselines or any Aito
answer exists. Data: `data/charts_model.py` at the commit before this note
(customised names varied, 2026-12-22).

## Question

When a new client entity joins, can Aito's `_predict group_account`, learned
from the accounting firm's already-mapped entities, map its accounts to the
group chart better than (B1) a two-digit-group rule and (B2) a fair
name-similarity rule a competent rule-builder would ship? And is its `$p`
calibrated well enough to propose an automation threshold?

## Set

- **Entities:** 30 per system (`fortnox_bas`, `abacus_kmu`) from
  `entity_chart`. **Held out:** entities 00-14 of each system, which are
  the test. **History:** entities 15-29.
- **Measured before registering** (data only, no answers):
  - 1,268 history rows;
  - 1,233 test accounts, of which 1,081 are base accounts and 152 are
    customised;
  - 79 of the customised accounts have a name that occurs nowhere in the
    history for their system (42 SE, 37 CH).
- **Base accounts are easy by construction.** Every entity carries them
  verbatim, so they are a sanity check, not evidence. The **primary
  endpoint is the customised accounts**. The novel-name subset is the
  hardest case and is reported on its own.

## The three arms, fixed now

**A. Aito.** Table `coa_history` with columns `system`, `country`,
`account_number`, `class_digit`, `group2` (String), `name` (Text),
`normal_balance` (String) and `group_account` (String). Loaded from the
history and optimised. Per test account: `POST /api/v2/_query
{"from": "coa_history", "where": {system, country, account_number,
class_digit, group2, name, normal_balance}, "predict": "group_account",
"select": ["$p", "$value"], "limit": 3}`. No other query shape is tried in
this run.

**B1. Two-digit rule.** Predict the group account most often mapped in the
history for the same system and `group2`. If that group is unseen, use the
same system and `class_digit`. Top-3 is the next most frequent in the same
order. Ties go to the group code that sorts first.

**B2. Name similarity**, the fair rule-builder:
- **BM25** (k1 = 1.2, b = 0.75) between the test account's name tokens and
  each history row's name tokens. The corpus is the history rows of the
  same system.
- **Normalisation:** lowercase, diacritics folded, punctuation removed.
- **Abbreviations:** a test token that was abbreviated (ended in ".")
  matches any row token it begins.
- **Row score:** BM25, plus 1.0 if the same `group2`, plus 0.5 if the
  same `class_digit`.
- **Prediction:** the group account of the best row. Top-3 is the
  distinct group accounts in order of their best row score.

## Measures

Top-1 and top-3 for all three arms, each with a Wilson 95% interval:

- customised accounts: **primary**;
- novel-name customised accounts;
- base accounts;
- each of the above by system.

Also:

- **Paired comparisons:** exact McNemar on the customised accounts, A
  against B1 and A against B2.
- **Calibration of A:** top-1 `$p` in bins 0-0.5, 0.5-0.8, 0.8-0.95 and
  0.95-1, with the count and the hit rate in each, for customised accounts
  and for all accounts.
- **Failures:** every customised account any arm gets wrong, with the
  three answers.

## Decision rules, fixed now

- **A beats a baseline** only if, on the customised accounts, its top-1 is
  at least 5 points higher **and** McNemar p < 0.05, on both engine
  versions. The demo may say "maps better than a name-matching rule" only
  if A beats **B2**.
- **An automation threshold can be proposed** (to Antti, not adopted here)
  only if some `$p` bin holds at least 30 customised accounts with a hit
  rate of at least 95%.
- **If A beats neither baseline,** the demo shows mapping as a suggestion
  with `$p` and `$why` for a person to confirm. It is not shown as
  automation.

## Run discipline

One run, on ghcr.io/aitohq/aito v2.12.0 and v2.13.3 in the manual probe
workflow, from the commit that follows this note. Anything that goes wrong
is a dated amendment here, and the rules stay. The result is published
whichever way it goes.

# Pre-registration 2: intercompany matching with pair features, and a hybrid

**Registered:** 2026-12-22, before the run and before its code is written.
It follows `ic-matching-preregistration.md` and its result
(`ic-matching-result.md`, run 51055154603), which stands as it is. That
result: Aito top-1 26.7% against the rule's 96.3%. The query carried the
month as a label the history had never linked, and had no notion of two
amounts being close. The CPO asked for one more attempt with the features a
matcher would actually compute (our ERP matching benchmark taught that the
gap can be query shape, not engine), plus a hybrid arm.

## Same set, same baseline

- **Data:** the same generator and seed as the first registration, so the
  same 602 history purchases and the same 217 test purchases. The
  candidates are the same, and so is the rule baseline, unchanged.
  `scripts/probe_ic_matching_hard.py` provides all three; the new probe
  imports them, and they are not edited.

## What is new: pair features, so a pairs table

The requested features describe a (purchase, candidate) pair, not the
purchase alone. `_predict` on the link can only take the purchase's own
fields in `where`. So the second arm is framed the standard way for pair
features: a table of candidate pairs, labelled. This query pattern is not
yet in the cheatsheet, and is registered here as new.

**`ic_pairs` rows**: one per history purchase × each of its candidates,
built with the same candidate rule as the test. Columns:

- `amount_diff`: `exact` (under 0.005), `le1` (≤ 1%), `le5` (≤ 5%), `more`;
- `lag`: the days from issue to booking, as `0-3`, `4-10`, `11-30`, `31+`;
- `same_kind`: `yes`, `no` or `unknown`. The buyer's kind is inferred
  from its text by this fixed keyword map (first match wins, after the
  first registration's normalisation):
  - `fee`: konserni, kons, mgmt, fee, management;
  - `goods`: tavara, goods, til, order;
  - `IT-lisenssit`: lis, licences, licence, microsoft, 365;
  - `IT-tuki`: tuki, support;
  - `Toimitilat`: toimitila, office, rent;
  - `Vakuutukset`: vak, vakuutukset, insurance;
  - none of these: `unknown`.
  The candidate's kind is its `kind`.
- `name_overlap`: the normalised tokens shared between the buyer's text
  and the candidate seller's name: `0`, `1` or `2+`;
- `is_match`: Boolean, true for the purchase's true sale.

No month label anywhere.

## The three arms

1. **Rule:** exactly as registered before.
2. **Aito with pair features:** for each test candidate,
   `POST /_query {"from": "ic_pairs", "where": {amount_diff, lag,
   same_kind, name_overlap}, "predict": "is_match", "select": ["$p",
   "$value"]}`. The candidate's score is `$p` of `is_match = true`
   (0 if true is not among the hits). Candidates are ranked by score,
   ties broken by the closest date. Top-1 `$p` is that score.
3. **Rule proposes, Aito gates:** the rule's top candidate, with arm 2's
   score for that candidate as its confidence.

## Measures

The same as before, for arms 1 and 2: top-1, top-3, by pair type,
calibration bins, every failure, and both directions with McNemar. For
arm 3:

- at the fixed threshold 0.80: the auto-rate (the share of test
  purchases auto-matched) and the precision among them;
- the auto-rate at the highest threshold-free operating point with
  precision ≥ 95%, read from the sorted scores. It is reported as
  descriptive, because it is chosen on the test set itself;
- the same for arm 2 alone, for comparison.

## Decision rules, fixed now

- **Arm 2 beats the rule** only if top-1 is at least 5 points higher and
  McNemar p < 0.05, on both engine versions.
- **The hybrid is the product story** if at 0.80 its precision is ≥ 95%
  with at least 20 auto-matched cases. Its auto-rate is then what the demo
  says.
- **If arm 2 still loses,** the result says so in the same words as
  before, and the demo uses the hybrid if it holds; if it does not, the
  rule with reasons per pair.

## Run discipline

One run, on both images, from the commit that follows this note. The first
registration and its result are not edited. Anything that goes wrong is a
dated amendment here.

## Amendment, 2026-12-22, before the run

A dry run without an engine (data and candidates only, no Aito answers
seen) showed two places where the code would not do what this note means:

- **History candidates.** The training pairs were meant to come from "the
  same candidate rule as the test". Applied to history as "exclude sales
  linked by an earlier booking", that leaves 1.9 candidates per history
  purchase, against 10.7 per test purchase: an easier task than the one
  tested. History pairs therefore use the 60-day window to the same buyer
  without excluding linked sales: 11.2 candidates per purchase, 6,718
  rows. The test candidates are unchanged.
- **Kind keywords.** Matched as whole tokens, "konsernipalvelumaksu" does
  not match "konserni", and 243 of 819 lines came out `unknown`. The
  keywords are stems, so they match as token prefixes: 23 lines are then
  `unknown` (all typos), and the inferred kind never contradicts the true
  kind.

Nothing else changes. The arms, the measures and the decision rules
stand.

# Pre-registration: recognising intercompany lines across two charts (ADR 0037)

**Status: FROZEN 23.12.2026** (Antti, confirmed in the build session). The
bars, the power rules, the pooling assumption and the tenant-isolated
descriptive arm stand as written below. Only dated amendments from the
engine-free dry run may follow, before the judged run.

**Registered:** 2026-12-23, before the code and before any run. Revised
the same day, before freezing, to add the primary arms T and M (below). The bars
in "Decision rules" are **proposed** here and **frozen by Antti**: until
he has frozen them, the run does not happen.

## Question

Given one ledger line of a group entity, is it intercompany, and of which
type (management fee, cost recharge, services, loan interest)? Where does
`_predict` beat a fair rule, and where is the rule already enough?

Recognition that a name rule already solves is not an Aito case. The arm
that matters is the one where the rule should fail: the Swiss
subsidiary, whose chart (Schulkontenrahmen KMU) has **no intercompany
accounts**, so its intercompany lines sit on 1100/2000 next to its third
parties.

## Data

`data/cross_border_group.py` (PR #110), two entities: Fjällvik Holding AB
(BAS, SEK) and Fjällvik Präzision AG (KMU, CHF). Two changes, made after
this note is committed and before the run:

1. **Two years.** The generator runs 2024-01 to 2025-12, so a time split
   leaves enough history. The ECB extract is widened to start 2023-12.
2. **Counterparty names, two conditions.**
   - **D0, exact:** every line names the counterparty exactly as the
     member register does. This is the generator as it is in #110.
   - **D1, as registers hold them:** each line's counterparty name is
     drawn per line from:
     - the exact name (55%);
     - casing, diacritics or legal form changed (20%), e.g. "FJALLVIK
       HOLDING", "Fjällvik Holding Aktiebolag";
     - the short trading name "Fjällvik" (10%);
     - the parent's former name, "Nordvik Invest AB", still in the other
       side's register (10%);
     - a one-character typo (5%).
     These rates are **assumptions**, with no published source, and are
     named as such in the generator's ASSUMPTIONS. They are illustrative,
     not measured. A D1 result holds only under them, is reported that way,
     and is never quoted. The rules get the same fuzzy tools on D1 as on
     D0 (R2, R3).

The registration number keeps the #110 shares: 90% of BAS lines, 60% of
KMU lines. The third-party look-alike (Fjällvik Bygg AB) is in both
conditions.

**Split by time, never by random rows:**
- history is 2024-01 to 2025-06;
- the test set is 2025-07 to 2025-12.

The test set is expected to hold about 25 intercompany lines and about
180 third-party lines per entity. Confidence intervals at that size are
wide; every rate is reported with its Wilson 95% interval.

## Leakage

- **BAS accounts give the answer away.** 1560, 1660 and 2460 are
  intercompany by definition. The BAS arms therefore exclude
  `account_number` and `balance_account` from every feature set. A
  separate arm with them included is reported as **"trivial"** and is
  never quoted as a result.
- **KMU accounts leak by a generator artefact.** In #110 only intercompany
  lines use 6900/2210 on the Swiss side. So the Swiss arms exclude the
  account features too.
- **Truth columns are never sent to the engine**, in history or in test
  rows: `true_ic_reference`, `planted` and `role`. History rows carry
  `true_ic_type` as the label.

## Arms

All arms run per entity (CH is the main arm, SE the comparison) and per
data condition (D0, D1).

- **R1, register rule:** the line is intercompany if its
  `counterparty_reg` equals a member's registration number, or its
  normalised counterparty name equals a member's normalised name.
  Normalising means: casefold, fold diacritics, strip punctuation, strip
  the legal forms AB, Aktiebolag, AG, GmbH, SA, Oy, Ltd.
- **R2, fuzzy register rule:** R1, or a token-set Jaccard ≥ 0.5 between
  the normalised name and any member's. This catches the short name, and
  will also catch the look-alike.
- **R3, R2 plus group words:** R2, or the text contains a token starting
  with koncern, konzern, intercompany or group.
- **Rule type:** for a line a rule calls intercompany, the most common
  type in history for the same entity and account; with no history for
  that account, "unknown".
- **A, Aito:**
  `POST /_query {"from": "entity_lines", "where": {...}, "predict": "true_ic_type", "select": ["$p", "$value", "$why"]}`.
  - The history rows are loaded into one collection.
  - `where` holds `entity_id`, `counterparty_name` (Text),
    `counterparty_reg` (when present), `text` (Text) and
    `invoice_currency`.
  - The line counts as intercompany when the top value is not "not
    intercompany".
  - **Gate:** act at top `$p` ≥ 0.85, propose at ≥ 0.50, a person below.
    This is ADR 0033's mapping, as Antti decided it.
- **A+acct, trivial:** A with `account_number` and `balance_account`
  added. Reported, never quoted.

The best rule for each arm is chosen as the one with the highest
accuracy **on the test set**. This favours the rule, deliberately.

## Measures

For each arm × entity × condition, on both engine images:

- **On intercompany:**
  - recall;
  - precision;
  - type accuracy among the lines correctly recognised.
- **On "not intercompany":** precision, i.e. how many lines called third
  party really are.
- **Aito's gate:**
  - the share of lines that act, propose and go to a person;
  - precision on intercompany among the lines that act;
  - precision on "not intercompany" among the lines that act.
- **Per-line comparison:** Aito against the best rule, McNemar on correct
  or incorrect, both directions counted.
- **Every failure listed:** line, truth, answer, `$p`, planted processes.

Holm correction over the four primary comparisons: CH-D1, SE-D1, CH-D0
and SE-D0.

## Prediction, stated now

- **On D0, R1 is perfect or nearly so on both entities.** Exact names
  meet an exact register. If that holds, recognition on exact names is
  **not an Aito case**, and the result says so.
- **On D1, R1 loses** the short and former names. **R2 gains** the short
  name and pays for it with the look-alike. **R3 gains** lines whose text
  carries group words. What is left for Aito is mainly a former name with
  no registration number on a line whose text has no group word (e.g.
  "Konstruktionsleistungen"): a small set. We do not predict that Aito
  wins.

## Decision rules (proposed; frozen by Antti)

1. **Aito beats the rule on an arm** only if all of these hold, on both
   images:
   - its intercompany recall is at least 5 points above the best rule's;
   - its intercompany precision is no more than 1 point lower;
   - Holm-adjusted McNemar p < 0.05.
2. **Auto-act is the product story on an arm** if, at the 0.85 gate:
   - intercompany precision is ≥ 98% with at least 20 acted intercompany
     lines;
   - "not intercompany" precision is ≥ 99%.

   If either fails, the demo proposes and never auto-acts.
3. **If the rule wins or ties,** the demo recognises with the rule and
   says so. Aito is then shown only for the type, and only if its type
   accuracy beats the rule type by ≥ 5 points.
4. **Nothing from D1 is quoted outside the demo,** because D1 rests on
   assumed rates. No number is published without Antti.

## Revision, 2026-12-23, before the bars are frozen: the primary Aito arms

The CPO's review: if recognition turns out rule-solved (as predicted
above), that is the honest "rules win here" arm. The Aito case in the
prospect's list is the judgement after it:
- predicting the **type** of a recognised line;
- **matching** the two sides when amounts, dates and rates differ.

Both are added here as the **primary** arms, with the same data, split,
leakage rules and engine images. Recognition stays, as the secondary arm.

### Arm T: the intercompany type

- **Lines:** the test lines that really are intercompany. Recognition is
  taken as given, so the type is measured on its own.
- **Values:** management fee, cost recharge, services, loan interest:
  the four types the verified accounts support. Goods sales and dividends
  need accounts not yet verified (BAS intercompany purchases and dividend
  income, KMU dividend income). They are a stated gap, not generated.
- **Rule baselines:**
  - TA: the most common type in history for the line's entity and
    account;
  - TK: a fixed keyword map on the text, tokens as prefixes, first match
    wins:
    - management fee: management, umlage;
    - cost recharge: vidarefakturering, weiterbelastung, licens, lizenz;
    - loan interest: ränta, zins, interest;
    - services: engineering, konstruktion;
    - no match: TA's answer.
  - The better of the two, chosen on the test set, is the bar.
- **Aito:** `_predict true_ic_type` over the history's intercompany lines.
  `where` holds `entity_id`, `account_number`, `text` (Text),
  `counterparty_name` (Text) and `invoice_currency`. The account is
  allowed here: it is evidence of type, not its definition. 3562 covers
  both fees and recharges, and a planted type mismatch puts a fee on a
  goods account.
- **Prediction:** the account and keyword rules are right on almost every
  line. Aito's chance is the type-mismatched lines, about 4% of
  purchases. **We do not predict that Aito wins.**

### Arm M: matching the two sides across currencies

- **Lines:** each test purchase that really is intercompany (the buyer's
  line).
- **Candidates:** the other entity's sales, issued 0 to 60 days before
  the purchase is booked, not yet matched.
- **Rule, RM:** applied in this order.
  1. If the purchase quotes a candidate's invoice number, that candidate.
  2. Otherwise, among candidates whose EUR amounts (each side at its own
     booking date's ECB rate) differ by at most 2%, the one closest in
     amount, then in date.
  3. Otherwise, no match.
- **Aito:** the pair-feature table of ADR 0036's second registration,
  with one feature added:
  - `fx_residual`: the EUR difference left once the rate-date part is
    removed (`src/ic_currency.py`), as `exact`, `le1`, `le5` or `more`;
  - `amount_diff` in EUR at the two sides' own dates;
  - `lag`;
  - `same_kind` (from arm T's rule);
  - `name_overlap`;
  - `reference_quoted`.
  The pairs are built from history purchases, with the same candidate rule.
  It is `_predict is_match`, the candidate's score is `$p` of true, and
  candidates are ranked by score, then date.
- **Hybrid, HM:** RM proposes, and arm M's score for that candidate gates
  it at the pending 0.80.
- **Prediction:** RM is right wherever the reference is quoted or the
  amounts agree. The cases where judgement is needed are the unreferenced
  partial and type-mismatched purchases. There are few of them (about 2-4
  in the test set), so a difference there cannot be significant. We
  predict that the hybrid's auto-rate and precision are the result worth
  reporting, as in ADR 0036.

### Measures added

- **T:**
  - type accuracy, with Wilson intervals;
  - by planted process;
  - McNemar against the best type rule.
- **M:**
  - top-1 and top-3;
  - "no match" counted correct only when the true sale is outside the
    window;
  - McNemar against RM;
  - HM at 0.80: the auto-rate, and the precision among the matches it
    acts on;
  - every failure listed.
- **Holm** over the primary comparisons: T and M, on CH-D1, SE-D1, CH-D0
  and SE-D0. That is 8 comparisons; recognition's 4 are secondary.

### Decision rules added (proposed; frozen by Antti)

5. **Aito beats the type rule** only if it is ≥ 5 points higher with
   Holm-adjusted McNemar p < 0.05, on both images.
6. **Aito beats RM** under the same rule, on top-1.
7. **The matching product story is the hybrid** if, at 0.80:
   - its precision is ≥ 95%;
   - it acts on at least 20 purchases across the test set.
8. **Otherwise,** the demo shows the rule's matches with their reasons,
   and the type from the rule. The 2.2 story is then "rules where rules
   work", said plainly.

## Revision, 2026-12-23, before the bars are frozen: power, and a larger set

**What a comparison can detect.** An exact two-sided McNemar test
looks only at the discordant lines: one side right, the other wrong.

- **The best case** is every discordant line favouring the same side. Then
  p = 2 × 0.5^k for k discordant lines. That takes k ≥ 6 for p < 0.05, and
  k ≥ 8 for p < 0.0083.
- **0.0083 is Holm's first threshold** over six primary comparisons (see
  "Comparisons" below).
- **The required N:** a 5-point effect makes 5% of the lines discordant
  in the best case. That needs **N ≥ 160 lines per comparison**, as a lower
  bound. Any discordant line favouring the other side raises it.

**At the planned size (one group), nothing primary is decidable:**

| Comparison | Expected test N |
|---|---|
| T, per entity | about 26 |
| M, per buyer entity | about 12-14 |
| M, the judgement cases | about 2-4 |

**So the set is enlarged,** with the generator's truth and stated rates
unchanged:
- **12 groups,** shaped as #110's, each with its own generated names,
  registration numbers and amounts, drawn per group from the same
  ASSUMPTIONS.
- **Aito's history** is all 12 groups' history months: an accounting
  firm's book of client groups. **This is an assumption, not a given.**
  Pooling several clients' books in one model is a data-governance choice
  that a real deployment makes, or refuses, per client. The demo states it
  wherever a pooled result is shown.
- **The rules** use each group's own register. Candidates for matching
  come only from the same group.
- **Row counts** stay under the free image's caps (10,000 rows per table):
  - recognition: about 8,800 history lines;
  - type: about 1,800 history intercompany lines;
  - matching pairs: about 5,500.
  The dry run checks these.

**Expected test N with 12 groups:**
- T: about 310 per entity;
- M: about 170 (CH buyers) and 145 (SE buyers), so M is **pooled across
  the two entities**: about 310 per data condition.

**Comparisons.** The primary set is now six:
- T on CH-D0, CH-D1, SE-D0 and SE-D1;
- M pooled, on D0 and D1.
Holm runs over these six. Recognition stays secondary.

**Declared descriptive in advance, whatever the result:**
- **T, tenant-isolated:** the same arm, but each group's test lines are
  predicted from that group's own history only. That means one collection
  per group, not a `customer_id` condition, because a condition is
  evidence, not a boundary (ADR 0012). Reported next to pooled T, per
  entity and condition, so the demo can say what isolation costs;
- M restricted to the judgement cases (unreferenced and partial, or
  type-mismatched purchases), about 25-50 in all;
- every result split by planted process;
- every recognition arm.

**When the discordant count is too small:** if a primary comparison has
fewer than 8 discordant lines, it is reported as **"not enough cases to
decide"**. That is neither a win nor a loss, and no bar is called met or
failed on it.

The hybrid's auto-rate and precision at 0.80 stay the headline for
matching (bar 7). Its "at least 20 acted purchases" is reachable at this
size.

## Run discipline

One run of `scripts/probe_ic_recognition.py` in the probe workflow, on
the public images v2.12.0 and v2.13.3. It runs from the first commit after
both of these:
- the generator changes above;
- Antti freezing the bars.

A dry run without an engine (data, splits, rules only, no Aito answers) is
allowed, to check that the code does what this note says. Anything it
changes becomes a dated amendment here, before the run. The result goes
to `ic-recognition-result.md`, and this note is not edited after the run.

## Amendment, 2026-12-23, after the engine-free dry run, before the judged run

The dry run built the data, splits and rules, with no engine and no Aito
answers (`scripts/probe_ic_recognition.py --dry-run`). Its sizes match the
power section:

| | D0 and D1 |
|---|---|
| History lines | 9,135 |
| Test lines | 3,025 |
| Test intercompany lines | 312 CH, 310 SE |
| Test purchases | 314 |
| History pairs | 4,231 |
| Candidates per test purchase | 4.8 |
| True sale inside the window | 314 of 314 |

Every table is under the free image's cap.

Three places where the code reads the note, stated so the run is judged
against them:

- **"Not yet matched" candidates.** Candidates are every sale in the
  window, with no exclusion of sales matched earlier. Excluding them makes
  each arm depend on its own earlier answers. Pre-registration 2 for
  intercompany matching did the same.
- **`same_kind`** uses TK (the keyword map, falling back to TA) on both the
  purchase and the sale.
- **Former names.** The former-name draw applies to lines naming the
  parent. On a line naming the subsidiary, which has no former name, it
  keeps the exact name.

**What the dry run already shows, without Aito:**

- **Type:** TK is right on 312 of 312 CH lines and 310 of 310 SE lines, on
  both conditions. TA is right on 99.0% of CH lines and 76.8% of SE lines.
  The generator's line texts are templated, so the keyword rule reads the
  type off them. Aito cannot be 5 points above 100%, so **T cannot meet bar
  5**. That is decided by the data, before the run. T is reported as
  measured. The templating is a limit of the generated set: real texts
  vary, and a set with varied texts would need a new registration.
- **Matching:** RM is right on 98.4% (309 of 314).
- **Recognition:**
  - D0: R1-R3 are 100% on both entities.
  - D1, CH: R1 97.0%, R2 98.2%, R3 98.7%.
  - D1, SE: R1-R3 99.8-99.9%.

Nothing else changes.

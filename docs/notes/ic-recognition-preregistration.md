# Pre-registration: recognising intercompany lines across two charts (ADR 0037)

**Registered:** 2026-12-23, before the code and before any run. The bars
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
     named as such in the generator's ASSUMPTIONS. A D1 result holds only
     under them, and is reported that way.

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

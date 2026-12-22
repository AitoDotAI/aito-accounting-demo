# Result: pairing intercompany lines without a shared reference

**Run:** 51055154603, 2026-12-22, from commit 8ad538b, exactly as
pre-registered in `ic-matching-preregistration.md`. Identical on
ghcr.io/aitohq/aito v2.12.0 and v2.13.3. There were 602 history purchases
and 217 test purchases, a mean of 10.7 candidates each, and the true sale
was always among the candidates.

## Decision, by the pre-registered rule

- **Aito does not beat the rule.** Aito's top-1 was 26.7% against the
  rule's 96.3%. McNemar: Aito was right where the rule was wrong once, and
  the rule was right where Aito was wrong 152 times (p < 0.0001).
- **The confidence gate holds.** With `$p` ≥ 0.80, Aito was right in all
  44 cases (100%). The gate needed at least 20 cases at 95% or more.

So, as the CPO set out beforehand, intercompany matching is shown only as
reasons per pair and a confidence gate, not as a win.

## Measures

| | Aito top-1 | Rule top-1 | Aito top-3 | Rule top-3 |
|---|---|---|---|---|
| all (217) | 26.7% | 96.3% | 51.2% | 100% |
| clean (173) | 25.4% | 97.7% | 49.1% | 100% |
| crossed a month end (31) | 32.3% | 96.8% | 64.5% | 100% |
| amount differs (10) | 30.0% | 80.0% | 50.0% | 100% |
| partial line (4) | 50.0% | 75.0% | 50.0% | 100% |
| recurring fixed amount (97) | 13.4% | 93.8% | 51.5% | 100% |
| seller name missing (40) | 20.0% | 95.0% | 47.5% | 100% |

**Calibration of Aito's `$p`** (top-1 hit rate):

| `$p` | cases | hit rate |
|---|---|---|
| 0-0.5 | 169 | 6.5% |
| 0.5-0.8 | 4 | 75% |
| 0.8-0.95 | 13 | 100% |
| 0.95-1 | 31 | 100% |

**Both directions.** Aito was right where the rule was wrong once; the rule
was right where Aito was wrong 152 times. 6 of the rule's 8 misses are the
two recharges that share the fixed amount 1,250.00 (IT licences and IT
support). There the buyer's English text ("IT support", "Microsoft 365
licences") shares no word with the seller's Finnish ("IT-tuki",
"IT-lisenssit"), so amount and date tie and the order decides. The other
two are a line booked for a different amount and a partial line without
its order number. The full failure list is in the run log.

## Why Aito lost here (diagnosis, after the run)

In 139 of Aito's 159 misses it picked a sale from a month or more before
the true one, often the same few old sales. The test purchases' true sales
were issued in or after November 2025. As a categorical value,
`issued_month = "2025-11"` never occurs among the history's linked sales,
while earlier months do. So `_predict` on the link gives the newest
candidates, the right ones, almost no weight. The registered query
therefore asked Aito to generalise a month label it has never seen. Aito
also has no notion of two amounts being equal or close, which is the
rule's strongest signal (3 points).

This is a finding about the query shape and the features, not proof that
Aito cannot pair intercompany lines. Payment matching in this demo works
(18/19 scoped, cheatsheet) because the bank text carries tokens the
invoice also has. Here the buyer's text overlaps the seller's only weakly,
and the decisive evidence is numeric and temporal.

## What follows

- **The demo** shows intercompany pairing with the rule, the reason per
  pair (timing or amount), and Aito's `$p` as the confidence gate:
  automatic where `$p` ≥ 0.80 (100% here), otherwise a person.
- **A second attempt** with features that generalise (no month label; the
  lag in days as a band; an "amount equal" flag computed per candidate)
  would be a new pre-registration with its own run. It is not done here,
  and this result is not revised by it.

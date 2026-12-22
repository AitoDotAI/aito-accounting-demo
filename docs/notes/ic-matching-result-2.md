# Result 2: intercompany matching with pair features, and the hybrid

**Run:** 51055988598, 2026-12-22, from commit 1e9ee10, as pre-registered in
`ic-matching-preregistration-2.md` (with its dated amendment, made before
the run). Identical on ghcr.io/aitohq/aito v2.12.0 and v2.13.3. The 217
test purchases are the same as in the first result. The pairs table had
6,718 rows (602 matches), and 90 distinct feature combinations were
queried.

## Decisions, by the pre-registered rules

- **Arm 2 (Aito with pair features) does not beat the rule.** Top-1 was
  97.7% against 96.3%. Aito alone was right 8 times and the rule alone 5
  times; McNemar p = 0.58. That is above the rule, but neither the
  5-point margin nor significance is met.
- **The hybrid is the product story.** The rule proposes, Aito gates. At
  the fixed threshold 0.80 it auto-matched 198 of 217 purchases (91.2%),
  and all 198 were right (precision 100%; the bar was ≥ 95% with ≥ 20
  cases).

The first result (26.7% for Aito) is not revised. That query carried a
month label and had no pair features. This one did, and the gap closed:
the query shape was the problem, as in the ERP matching benchmark.

## Measures

| | Arm 2 top-1 | Rule top-1 | Arm 2 top-3 | Rule top-3 |
|---|---|---|---|---|
| all (217) | 97.7% | 96.3% | 100% | 100% |
| clean (173) | 98.8% | 97.7% | 100% | 100% |
| crossed a month end (31) | 100% | 96.8% | 100% | 100% |
| amount differs (10) | 90.0% | 80.0% | 100% | 100% |
| partial line (4) | 50.0% | 75.0% | 100% | 100% |
| recurring fixed amount (97) | 97.9% | 93.8% | 100% | 100% |
| seller name missing (40) | 97.5% | 95.0% | 100% | 100% |

**Gating at 0.80:**

| | auto-matched | precision |
|---|---|---|
| hybrid (rule's choice, Aito's score) | 91.2% (198) | 100% |
| arm 2 alone | 93.6% (203) | 99.0% |

**Calibration of arm 2's top score:**

| score | cases | hit rate |
|---|---|---|
| 0-0.5 | 12 | 75% |
| 0.5-0.8 | 2 | 100% |
| 0.8-0.95 | 203 | 99.0% |
| 0.95-1 | 0 | none |

No score reached 0.95: the probabilities are smoothed, and identical
features give identical scores. The registered "highest auto-rate at ≥ 95%
precision" is 100% for both gated arms, because each is above 95% overall.
As registered, that figure is descriptive and says nothing more here.

## Both directions

- **The 8 the rule missed, Aito got.** Six are the recharges that share
  1,250.00 (IT licences against IT support), where the clerk's English
  shares no word with the seller's Finnish. The inferred kind (`same_kind`)
  separates them; the rule's word overlap cannot. Two are lines booked for
  a different amount, and a partial line.
- **The 5 Aito missed, the rule got.** Two are the 2,400.00 rent recharge:
  two candidates have identical pair features, so Aito ties them and the
  date decides wrongly. It does so with a high score (0.93 and 0.95):
  those two are arm 2's only confident errors. One is a line booked for a
  different amount, and two are the halves of a split goods lot. In the
  split, the order number is the decisive evidence, and the pair features
  do not carry it.
- **Why the hybrid is clean.** Each of the rule's 8 misses got an Aito
  score of about 0.02 for the rule's choice, far below the gate. They go
  to a person, so nothing wrong is auto-matched. Aito's two confident
  errors do not reach the hybrid, because there the rule's own choice was
  right.

## What the demo says

"The rule proposes the pair. Aito says how sure it is. Above 0.80 the pair
is matched automatically, 91% of intercompany lines in this test, with no
errors; the rest go to a person with the reason (timing or amount)." It is
not "Aito out-matches the rule": that was not shown. The numbers come from
synthetic data, and the demo says so until they are measured on real
intercompany lines.

# Result 2: COA mapping once sub-account numbers stop leaking

**Run:** 51092648509, 2026-12-22, from commit cfb40fa, as pre-registered in
`coa-mapping-preregistration-2.md`. Rates are identical on
ghcr.io/aitohq/aito v2.12.0 and v2.13.3 except Aito's, which differ by up
to 2 points; both are shown. 152 customised test accounts: 93 with a new
name, and 14 whose number the history uses for a different group line.

## Decisions, by the pre-registered rules

- **Aito beats the two-digit rule (B1):** Aito alone was right 27 and 29
  times, B1 alone 3 times; p < 0.0001.
- **Aito does not beat the BM25 name rule (B2); the name rule is better.**
  B2 alone was right 21 and 19 times, Aito alone 6 times; p = 0.006 and
  0.015, in B2's favour.
- **No threshold can be proposed.** The top `$p` bin (≥ 0.95) was right
  92.8% (v2.12.0) and 94.9% (v2.13.3) of the time, under the registered
  95%. **This withdraws the 0.95 proposal from the first result,** which was
  an artefact of the leaking numbers.

## Measures (customised accounts unless said; top-1, Wilson 95%; top-3)

| | Aito | B1 two-digit | B2 name (BM25) |
|---|---|---|---|
| customised, 152 (**primary**) | 84.9-86.2% (78-91); 98.0% | 69.1% (61-76); 94.7% | **94.7%** (90-97); 98.7% |
| novel-name, 93 | 81.7-82.8%; 96.8% | 66.7%; 94.6% | 91.4%; 97.8% |
| number misleads, 14 | 28.6% (12-55) | 0% | **100%** (78-100) |
| Fortnox/BAS, 79 | 91.1% | 73.4% | 91.1% |
| Abacus/KMU, 73 | 78.1-80.8% | 64.4% | 98.6% |
| base, 1,081 | 100% | 86.9% | 100% |

**Calibration of Aito's top-1 `$p`** on the customised accounts (v2.13.3):

| `$p` | cases | right |
|---|---|---|
| 0-0.5 | 8 | 25% |
| 0.5-0.8 | 25 | 76% |
| 0.8-0.95 | 22 | 82% |
| 0.95-1 | 97 | 94.8% |

The ranking is meaningful: low `$p` means lower accuracy. But the top bin
is not clean enough to automate.

## Why

**Aito follows the account number, even when the number misleads.** The
query sends `account_number` as an exact categorical feature. Where an
entity reused a number that means something else elsewhere, Aito took the
other meaning, sometimes confidently: "Online-Werbung" on 6100 went to
administration at 0.97; "Porto extern" on 6800 went to depreciation at
0.90. The name rule ignores the number and was right on all 14. In return,
Aito got right what token overlap cannot: "Mobilabonnemang" (B2 sent it to
administration) and "Hotell intern" (B2 sent it to revenue).

The first result's 100% was the number carrying the answer, as its
caveat 2 suspected.

## What follows

- **For the demo,** as decided beforehand: mapping as suggestions with
  `$p` and `$why`, and the low-`$p` names marked "a person checks these".
  No threshold and no accuracy claim.
- **A third attempt is a new pre-registration, if wanted.** For example,
  the same query without `account_number`, so that name, number prefix and
  class carry the evidence, compared with the same baselines. Not run here.

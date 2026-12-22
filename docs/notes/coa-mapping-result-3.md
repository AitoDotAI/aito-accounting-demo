# Result 3: three Aito shapes for COA mapping, registered together

**Run:** 51094243885, 2026-12-22, from commit 01fbd00, as pre-registered in
`coa-mapping-preregistration-3.md` (registered in b9e2ab3). Those commits
were rebased when merging; the originals are kept on the branch
`archive/coa-mapping-3-as-registered`. Fresh data (seed
`prereg3-2026-12-22`): 168 customised test accounts, 83 with a new name,
17 whose number misleads. Identical on ghcr.io/aitohq/aito v2.12.0 and
v2.13.3, except arm A3 (one point apart; both shown). `$knn` (A2) ran on
both versions.

## Decisions, by the pre-registered rules

Six comparisons on the customised accounts, Holm-corrected:

- **Every Aito arm beats the two-digit rule (B1):** by 22.6 to 29.2
  points; Holm-adjusted p < 0.0001.
- **No Aito arm beats the BM25 name rule (B2).** B2 is better than every
  arm, significantly: B2 alone was right 23 (A1), 12 (A2) and 17 to 19 (A3)
  times; no Aito arm was ever right where B2 was wrong. Holm-adjusted
  p ≤ 0.0005.
- **No threshold can be proposed,** because no arm beats B2. So the demo
  says nothing about "maps better than a name-matching rule".

## Measures (top-1, Wilson 95%)

| | A1 no number | A2 + `$knn` | A3 BM25 proposes, Aito re-ranks | B1 two-digit | B2 BM25 name |
|---|---|---|---|---|---|
| customised, 168 (**primary**) | 85.7% (79.6-90.2) | 92.3% (87.2-95.4) | 88.1-89.3% | 63.1% (55.6-70.0) | **99.4%** (96.7-99.9) |
| novel-name, 83 | 79.5% | 84.3% | 83.1-85.5% | 67.5% | **98.8%** |
| number misleads, 17 | 58.8% | 88.2% | 64.7% | 5.9% | **94.1%** |
| Fortnox/BAS, 81 | 91.4% | 96.3% | 91.4-93.8% | 65.4% | 100% |
| Abacus/KMU, 87 | 80.5% | 88.5% | 85.1% | 60.9% | 98.9% |
| base, 1,085 | 100% | 100% | 100% | 87.4% | 100% |

**Calibration** on the customised accounts (top-1 hit rate by `$p`, v2.13.3):

| `$p` | A1 | A2 | A3 |
|---|---|---|---|
| 0-0.5 | 45% (11) | 84% (69) | 58% (19) |
| 0.5-0.8 | 56% (25) | 90% (21) | 67% (21) |
| 0.8-0.95 | 75% (24) | 100% (14) | 86% (21) |
| 0.95-1 | 99.1% (108) | 100% (64) | 100% (107) |

## What it shows

- **Dropping the account number removed most of Aito's confident errors.**
  `$knn` on the name was clearly the best Aito shape. It took the
  misleading-number accounts from 59% to 88%, which is the same lesson as
  our ERP line-matching benchmark.
- **On this data a name rule is simply very good: 99.4%.** The customised
  names are generated from their parent's name with qualifiers and
  abbreviations, so they share words with it. That lexical regularity is
  exactly what BM25 is built for. Real charts are messier (free-form names,
  accounts used against their name), and this run does not measure them.
- **Three registrations on synthetic data have now answered the question
  they can.** Aito does not beat a fair name rule on generated charts. A
  further attempt on generated data would be tuning on it. What would
  settle it is a real mapped chart from a client group.

## Conclusion (CPO, 2026-12-22)

On generated charts, a name rule wins. The COA probe line stops here: a
fourth attempt on generated data would be tuning on it. A real mapped
chart, for example from one of the prospect's client groups, is the
re-test.

## For the demo (unchanged, as decided)

Mapping is shown as suggestions with `$p` and `$why`, and low-`$p` names
are marked "a person checks these". No threshold, no accuracy claim. If an
Aito shape is used there, it is A2 (no number, plus `$knn`): the best of
the three here, and the one whose low scores mark the hard names.

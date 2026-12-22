# Result: mapping entity accounts to the group chart

> **2026-12-22, later:** superseded for any threshold or accuracy statement
> by `coa-mapping-result-2.md`. With sub-account numbers that no longer
> carry the answer, the BM25 name rule beats Aito, and no threshold can be
> proposed. This result stays as it was measured.

**Run:** 51091628755, 2026-12-22, from commit 2f7a035, as pre-registered
in `coa-mapping-preregistration.md`. Identical rates on
ghcr.io/aitohq/aito v2.12.0 and v2.13.3; the calibration bins moved by one
case. 1,268 history rows; 1,233 test accounts, of which 152 are customised
and 79 have a name new to the history.

## Decisions, by the pre-registered rules

- **Aito beats the two-digit rule (B1).** On customised accounts Aito was
  right where B1 was wrong 18 times, and B1 never; p < 0.0001.
- **Aito does not beat the name rule (B2).** Aito alone was right 2 times,
  B2 alone never; p = 0.5. So the demo does **not** say "maps better than a
  name-matching rule".
- **A threshold can be proposed to Antti:** 0.95. In that bin Aito was right
  in 142 of 142 customised accounts on v2.12.0 (141 of 141 on v2.13.3),
  Wilson lower bound 97.4%. It is a proposal only; see the caveats below.

## Measures (top-1, Wilson 95% interval; top-3)

| | Aito | B1 two-digit | B2 name (BM25) |
|---|---|---|---|
| customised, 152 (**primary**) | 100% (97.5-100); 100% | 88.2% (82.1-92.4); 100% | 98.7% (95.3-99.6); 99.3% |
| novel-name customised, 79 | 100% (95.4-100); 100% | 79.7% (69.6-87.1); 100% | 97.5% (91.2-99.3); 98.7% |
| base, 1,081 | 100% (99.6-100) | 86.9% (84.7-88.8) | 100% (99.6-100) |
| customised, Fortnox/BAS, 79 | 100% (95.4-100) | 88.6% (79.8-93.9) | 98.7% (93.2-99.8) |
| customised, Abacus/KMU, 73 | 100% (95.0-100) | 87.7% (78.2-93.4) | 98.6% (92.6-99.8) |

**Calibration of Aito's top-1 `$p`** on the customised accounts (v2.12.0):

| `$p` | cases | right |
|---|---|---|
| 0.5-0.8 | 6 | 6 |
| 0.8-0.95 | 4 | 4 |
| 0.95-1 | 142 | 142 |

There were no cases below 0.5. The lowest scores fall on the hardest
names: the abbreviation "Webb." at 0.57, and "Webbhotell Microsoft" at
0.77.

## Both directions

- **B1 fails on IT sub-accounts.** Its two-digit group (65xx) is mostly
  consulting or administration in the history, so "Molntj. AWS", "Software
  licences" and "Cloud-Dienste" land in the wrong line.
- **B2 misses two.** "Webb." (abbreviated, mapped to revenue) and
  "IT-Support extern" (mapped to administration). Aito got both, the first
  at `$p` 0.57.
- **Nothing B2 got right, Aito got wrong.**

## Caveats that limit what this shows

1. **Near the ceiling.** The customised accounts are generated from the
   base names with qualifiers and abbreviations, so even a name rule
   scores 98.7%. Real charts will be harder: free-form names, odd
   numbering, accounts used against their name.
2. **The number carries the answer here, which real charts may not.** The
   generator gives a sub-account the first free number after its parent,
   so "6541" recurs across entities and always means the same group line.
   Aito can use the number itself as evidence. Real entities number their
   own accounts less regularly.
3. **Synthetic.** The base accounts are quoted from the published charts,
   but the entities and their customisations are generated. A real mapped
   chart from a client group is what would make these numbers quotable.

So: this shows the query shape works and its `$p` ranks the hard cases
lowest. It does not yet show how much Aito adds over a name rule on real
charts. Any number from here outside the demo is a published number and
needs Antti.

# Result: intercompany type, matching and recognition across two charts

**Internal, synthetic data only. Any figure used outside the repo (deck, mail, page) needs Antti's OK.**

**Run:** GitHub Actions 51270021764, 2026-12-23. This is the one judged run of
`ic-recognition-preregistration.md` (FROZEN 23.12.2026), on its dry-run
amendment. It ran on the public images v2.12.0 and v2.13.3. The data is
synthetic: 12 groups, 2024-2025, history to 2025-06, test from 2025-07.
D1 rests on illustrative name rates, so no number here is quoted outside
the demo.

## Verdict against the frozen bars

| Bar | Result |
|---|---|
| 5. Aito beats the type rule | **Not met.** Not enough cases to decide: 0 discordant lines on every arm. |
| 6. Aito beats the matching rule RM | **Not met.** Not enough cases to decide: 5 discordant lines, all in Aito's favour, fewer than 8. |
| 7. The hybrid is the matching product story | **Met, on both images and both conditions.** |
| 8. Otherwise, the rule | The demo uses the rule for the type, and the hybrid for matching. |

Holm over the six primary comparisons: T gives p = 1.0 on all four arms;
M pooled gives p = 0.0625, adjusted 0.375, on D0 and D1.

## Type (arm T)

| | CH, D0 and D1 | SE, D0 and D1 |
|---|---|---|
| TA (account) | 99.0% (309/312) | 76.8% (238/310) |
| TK (keywords), the best rule | 100% | 100% |
| Aito, pooled history | 100% (Wilson 98.8-100) | 100% |
| Aito, tenant-isolated (descriptive) | 100% | 100% |

- Aito acts (`$p` ≥ 0.85) on every line.
- This holds for every planted process, the type-mismatched lines
  included.
- As the dry-run amendment said before the run: the generator's texts are
  templated, so the keyword rule reads the type off them. **This arm
  measured the generator, not the problem.** Isolation costs nothing here,
  for the same reason.

## Matching (arm M, pooled over both buyer entities, 314 purchases)

| | D0 and D1, both images |
|---|---|
| RM (reference, else EUR amounts within 2%) | 98.4% (309/314; Wilson 96.3-99.3) |
| Aito top-1 | 100% (314/314; Wilson 98.8-100) |
| Aito top-3 | 100% |
| **Hybrid at 0.80** | **309 acted (98.4%), precision 100% (Wilson 98.8-100)** |
| Judgement cases, descriptive (n = 14) | Aito 14/14, RM 13/14 |

**The five purchases RM got wrong** were all unreferenced:
- **Four** were monthly fees or recharges. RM took a sale from an earlier
  month whose amount was within 2%, because recurring fees look alike.
  Aito took the right month at `$p` = 0.98.
- **One** was a partial booking at 50-90% of the invoice, outside RM's 2%
  window. RM gave no match. Aito ranked the true sale first, at a low
  `$p` = 0.04.

**The gate.** It held back all four of RM's wrong proposals and acted on
every right one. That is the hybrid's whole contribution here: the same
auto-rate as the rule, with the rule's errors caught. On these four cases
Aito's own top-1 was right, so a demo can show it as the suggestion a
person confirms.

## Recognition (secondary, descriptive in advance)

- **D0, exact names:** R1 is 100% on both entities, and so is Aito. Not an
  Aito case, as predicted.
- **D1, SE:** the rules are 99.9-100%; Aito is 100%.
- **D1, CH**, the main recognition arm (312 intercompany lines and 1,071
  third-party lines):

| | v2.12.0 | v2.13.3 |
|---|---|---|
| R1 / R2 / R3: intercompany recall | 86.5 / 92.0 / 94.2% | the same |
| Aito: intercompany recall | 97.8% | 96.5% |
| Aito: intercompany precision | 100% | 100% |
| Aito: "not intercompany" precision | 99.4% | 99.0% |
| Acted intercompany lines (precision) | 302 (100%) | 259 (100%) |
| Acted "not intercompany" precision | 100% | 99.3% |
| McNemar against R3 | 18 vs 7, p = 0.043 | 18 vs 11, p = 0.26 |

Every rule has 100% intercompany precision. Aito's misses are all lines
naming the parent by its **former name**, plus, on v2.13.3, four typos.
They have no registration number and no group word, as predicted. The two
engine versions differ here, in confidence (302 against 259 acted) and in
four typo lines. The arm is descriptive, so no bar is judged on it.

## What this supports, and what it does not

- **Supported**, on generated data only: a rule that proposes and an Aito
  gate that holds back its doubtful matches. On this set the gate caught
  every wrong proposal and cost no auto-rate. That is the matching story
  for 2.2, with the caveat that the set is synthetic.
- **Not supported:**
  - Aito beating a type rule. The templated texts decide it.
  - Aito beating the matching rule. Five cases cannot decide it.
  - Any recognition claim.
- **The next registration** needs line texts that vary as real ones do
  (sources, abbreviations, mixed languages, at stated rates), so that the
  type and recognition arms measure the problem. It is drafted, not run.

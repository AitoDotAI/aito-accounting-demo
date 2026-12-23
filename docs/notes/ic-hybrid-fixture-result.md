# Result: the merged intercompany hybrid on the demo fixture

**Internal, synthetic data only. Any figure used outside the repo (deck,
mail, page) needs Antti's OK.**

**Run:** 2026-12-23, 11:50Z, once, in the hold the CPO booked
(11:50–12:25Z). `holds.py` exited 0, AC was online, and the battery was
not discharging. The engine was `ghcr.io/aitohq/aito:v2.14.0` on
`127.0.0.1:19852`, and it was stopped by its id at 11:50:28Z.

**Pre-registration:** `ic-hybrid-fixture-preregistration.md` (#124).
**Script:** `scripts/measure_ic_hybrid_fixture.py`, at the commit that adds
this note. Nothing was tuned, and the gate was fixed at 0.80.

## Stop rule

The counts matched the pre-registered ones: 2,376 purchases, 704
unreferenced and 3,907 `ic_pairs` rows. No amendment was needed.

## Figures (Wilson 95% intervals)

| | Count | Rate | Wilson 95% |
|---|---|---|---|
| Auto-rate: auto-matched / unreferenced | 687 / 704 | 97.6% | 96.2–98.5% |
| Auto precision: right / auto-matched | 687 / 687 | 100% | 99.4–100% |
| Rule top-1: proposal right / unreferenced | 704 / 704 | 100% | 99.5–100% |

- **Wrong auto matches: 0.** The rule made no wrong proposals, so there
  was nothing for the gate to hold back or let through.
- **Person queue: 17 purchases.** The reasons were amount (15) and amount
  and timing (2). The rule's proposal was right for all 17.

## Reading, as pre-registered

**The gate is safe on the demo's data.** It let no wrong pair through, and
the Wilson lower bound of auto precision is 99.4%, above the 95% bar.

## What this run does not show

The rule alone is right on every one of the 704 purchases. On this
fixture, then, the gate never had a wrong proposal to stop. Its only
effect was to send 17 right pairs to a person. The run shows the gate
does not block the view's automatic matches on the data the demo shows.
It does not show that the gate catches wrong proposals: this fixture
contains none.

The evidence that the gate holds wrong pairs back remains
`ic-matching-result-2.md`, on the probe's generator. Following the
pre-registration, the two runs are not pooled. If the demo is to say that
"Aito gates" a rule that errs, it needs a fixture where the rule errs.
That choice of wording and fixture is Antti's.

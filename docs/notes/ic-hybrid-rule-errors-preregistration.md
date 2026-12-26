# Pre-registration: does the gate hold back the rule's wrong proposals?

**Registered:** 2026-12-23, before any run on this fixture. Nothing is
scored until Antti picks option (A) on item 48, and the run happens in a
hold the CPO books. **If he picks (B), this is not run.**

**Internal, synthetic data only. Any figure used outside the repo (deck,
mail, page) needs Antti's OK.**

## Question

The first run (#124, result in #126) found the gate safe on the demo's
fixture. But the rule's first proposal was right on all 704 purchases, so
the run could not show the gate stopping a wrong proposal. This run uses
the fixture from #127, where shared-service recharges make the rule err.
It asks:

1. Of the rule's wrong proposals, how many does the gate hold back?
2. Are the automatic matches still right, as in #126?

## Data

- **Fixture:** `data/generate_books.py`, then
  `data/generate_groups.py --shared-services`, at the commit that adds
  this note. Both are seeded by hashes. The assumptions are listed in
  `SHARED_SERVICES` (data/groups_model.py).
- **Subset, a seeded random draw of groups (amended 2026-12-23, before
  any draw or run).** The free engine image caps a table at 10,000 rows,
  and the whole fixture has 30,456 `ic_pairs` rows, so not every group
  fits. The first version of this note took the seven smallest groups.
  That choice was blind, but it would let the result speak only for small
  groups, so the CPO asked for a random draw instead:
  - Sort the 16 group ids, then shuffle them with Python's
    `random.Random(20261223).shuffle`.
  - Take the longest prefix of the shuffled list whose training pairs
    total at most 10,000.
  - Each group's pair count is `ic_pairs_table` over that group's own
    lines.
  - The seed and the rule are fixed here and committed before the draw
    is made. The draw reads pair counts only: no rule proposal, score or
    error.
  - The drawn groups and the expected counts are added below, as a dated
    amendment, before anything is scored. The result note prints the
    pair-count distribution of the drawn groups beside all 16.
- **Expected counts (stop rule):** set by the draw amendment. Any later
  difference stops the run.
- **Draw amendment, 2026-12-23, after the draw and before any scoring.**
  - **Drawn:** the seed gives GRP-Itä, GRP-Niemi, GRP-Lumi, GRP-Kotka,
    GRP-Vantaa and GRP-Aalto: six of the 16 groups.
  - **Expected counts:** 2,184 purchases, of which 673 are unreferenced,
    and 9,490 `ic_pairs` rows.
  - **Training pairs per group:** the drawn groups have 958, 1,216,
    1,240, 1,551, 1,810 and 2,715. All 16 have 958 to 3,535 (median
    1,555).
  - **A stated limit:** the prefix rule stops at the first group that
    does not fit, so a large group is more likely to end the draw than to
    enter it. None of the three largest groups (2,794 to 3,535 pairs) is
    in the draw. The result therefore speaks for groups of up to about
    2,700 training pairs, and the result note says so.
- **Truth:** `true_reference`, as in #124. Train and test are disjoint by
  construction, also as in #124.

## Engine and procedure

The same as #124: `ghcr.io/aitohq/aito:v2.14.0` on loopback, only
`ic_pairs` loaded, the app's path per group (`match_unreferenced`,
imported), one run, the gate fixed at 0.80. The holds check and the power
rule are checked at the start, and the container is stopped by its id.

## What is reported

Everything in #124's list: auto-rate, auto precision, rule top-1, wrong
proposals held back and let through, and the person queue by reason.
Wilson 95% intervals throughout. In addition:

- **Held-back share:** the rule's wrong proposals that the gate sent to a
  person, over all of the rule's wrong proposals, with a Wilson interval.
  Each one let through is listed, with its features, `$p` and the true
  sale.

## How it is read, stated now

- **Too few errors to say:** if the rule makes fewer than 10 wrong
  proposals in the subset, the run is reported as inconclusive on
  question 1, and no claim is made about the gate catching errors.
- **"The gate holds back the rule's errors on this fixture"** holds only
  if none was let through, or the Wilson lower bound of the held-back
  share is at least 0.90.
- **"The gate is safe on this fixture"** has the same test as #124: no
  wrong automatic match, or a Wilson lower bound of auto precision of at
  least 0.95.
- Otherwise the result note lists the wrong pairs let through, and the
  wording of item 48 goes back to Antti.
- These figures describe this subset of a synthetic fixture. They are not
  pooled with #126 or with `ic-matching-result-2.md`.

## Out of scope

As in #124: changing the gate, the rule or the features, and
tenant-isolated training. The full 16-group fixture would need an engine
without the row cap, which is spend and therefore Antti's.

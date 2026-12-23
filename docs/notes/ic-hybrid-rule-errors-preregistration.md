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
- **Subset, fixed now by size alone:** the free engine image caps a table
  at 10,000 rows, and the whole fixture has 30,456 `ic_pairs` rows. The
  run takes the **seven groups with the fewest training pairs**:
  GRP-Vantaa, GRP-Suomi, GRP-Tornio, GRP-Lumi, GRP-Aalto, GRP-Ilmarinen
  and GRP-Kotka, with 8,838 pairs. The subset was chosen from pair counts
  only, before any rule error or score was looked at in it. The app
  trains on the groups that exist, so this is the app's own path on a
  group of seven.
- **Expected counts (stop rule):** 2,088 purchases, of which 655 are
  unreferenced, and 8,838 `ic_pairs` rows. Any difference stops the run;
  it is recorded as a dated amendment before anything is scored.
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

# Pre-registration 2: COA mapping once sub-account numbers stop leaking (ADR 0037)

**Registered:** 2026-12-22, before its probe exists and before any Aito
answer on this data. It follows `coa-mapping-preregistration.md` and its
result (`coa-mapping-result.md`, run 51091628755), which are not edited.
That result's caveat 2: the generator gave each sub-account the first free
number after its parent, so all 45 customised numbers meant one group line
in every entity, and the number carried the answer.

## Question

With sub-account numbers drifting as real charts do, does Aito's
`_predict group_account` separate from the BM25 name rule (B2)? It is also
compared with the two-digit rule (B1).

## Set

- **Data:** `data/charts_model.py` with `numbering="drift"` (the default
  since the commit before this note). It is the same generator otherwise:
  30 entities per system, entities 00-14 held out, 15-29 as history.
- **Measured before registering** (data only, no answers):
  - 1,268 history rows; 1,233 test accounts, of which 152 are customised.
  - 93 of the customised accounts have a name new to the history.
  - Of the customised accounts, 114 have a number the history never uses,
    and 14 have a number the history uses for a different group line.
  - Across all entities, 325 distinct numbers, 23 of which mean different
    things in different entities.

## Arms, measures, decision rules

**Unchanged from the first registration:** the arms A (Aito, the same
query shape and table), B1 and B2 (the same code); the measures (Wilson
intervals, the splits by base, customised, novel name and system,
calibration, failures); and the decision rules (A beats a baseline only at
≥ 5 points and McNemar p < 0.05 on both engine versions; a threshold may
only be proposed to Antti for a bin with ≥ 30 customised accounts at
≥ 95%).

**One added subset**, reported and not decided on: the customised accounts
whose number the history uses for a different group line (14). That is
where reading the number misleads.

**For the demo either way** (CPO, 22.12): mapping is shown as suggestions
with `$p` and `$why`, and the low-`$p` names as "a person checks these".
No accuracy claim outside the demo.

## Run discipline

One run, on v2.12.0 and v2.13.3, from the commit that follows this note.
Amendments are dated, and the rules stay.

# Verification: CFO spend view (ADR 0033)

**Date:** 2026-12-22 · **Branch:** `feat/cfo-spend-root-cause` · **PR:** #87
**Pass:** hand-driven adversary, real Chrome against the built static
frontend (`next build`, `frontend/out/`), every `/api` call stubbed.

## What this pass can and cannot say

The **euro figures** in the stubs come from the real fixture
(`data/invoices.json`) through the real `build_report`. So the sums, the
range, the booked-only filter, the "all others" row and the "no data"
cases are the app's own output on real tenants.

The **Aito parts are fakes**: one vendor given lift ×3.4, one flagged line
with a made-up `$why`, one overridden line. They test that the page renders
and guards these states. They say nothing about what Aito returns for these
tenants. Aito's behaviour is verified separately, on synthetic rows, by
`.github/workflows/probe-relate-month.yml` (runs 51040109324, 51041807112,
51042679462, 51044899094, 51045201866). **No Aito number has been seen on
real tenants yet.** That needs a local engine with the demo data (Antti's
yes is pending).

## Scenarios tried (22 scripted checks, grouped below; all pass after the fixes)

| # | Scenario | Result |
|---|---|---|
| 1 | CUST-0001, pick 2025-12: the request carries `month=2025-12` | pass |
| 2 | Spend card, forecast labelled "not an Aito prediction" | pass |
| 3 | Lift shown for the stubbed vendor; others read "not unusual" | pass |
| 4 | "All others (12)" row present and **not** clickable (no lines request) | pass |
| 5 | Click a vendor → lines requested for that vendor | pass |
| 6 | Overridden line says "corrected by a person; no explanation shown", no `?` | pass |
| 7 | Exactly one `?` among the lines (the flagged, uncorrected one) | pass |
| 8 | `?` opens the why popup: base 20% × 4.1 = 82% for GL 5400 | pass |
| 9 | "at stake if nobody looks … Not a saving" | pass |
| 10 | Switch tenant in place → request for the new tenant, **without** the month picked for the old one | pass |
| 11 | The old tenant's lines are gone after the switch | pass |
| 12 | CUST-0063 (12 booked invoices in its latest month) → "too few invoices to say" | pass |
| 13 | First month of history (2024-05) → both comparisons read "no data" | pass |
| 14 | First month → forecast gives its reason, not €0–€0 | pass |
| 15 | v1 path (`with_lift=False`) → "needs the Aito v2 API" | pass |
| 16 | Backend error answer → its text is shown | **failed, fixed** |
| 17 | Lines held in flight for CUST-0001, tenant switched, then released → not shown on CUST-0063 | pass |
| 18 | 390×844: no horizontal page scroll | pass |
| 19 | 390×844: the drivers table scrolls inside its card (401 px in 360) | pass after fix |
| 20 | 390×844: the Aito sheet starts closed (top at 844 = viewport bottom) | pass |

## Failures found and fixed in this pass

1. **An error answer crashed the page.** `/api/cfo/report` answers
   `{"error": …}` when Aito fails, and the month picker read
   `report.months_available.length` from it. The whole route fell to
   Next's "This page couldn't load". The page now keeps the error answer
   apart from a report and shows its text. (`06-error.png` is from before
   the fix; the check passes after it.)
2. **The driver note read "the 9largest are shown".** It counted the
   "all others" row and lost a space. It now says "The 8 largest are shown,
   and any others are summed in one row."
3. **At 390 px the drivers table was cut off inside its card.** The Change
   and Unusual columns were clipped. The tables now scroll inside their
   cards.

## Fixed earlier, from the CPO review of 3cbcbe6 (unit and endpoint tests, not this pass)

- A line corrected after the lines were cached kept its `$why` for up to
  ten minutes. Now the scan is cached and the override join runs on every
  request (`test_a_line_corrected_after_it_was_shown_loses_its_why_on_reopen`).
- `/api/anomalies/scan` and its precomputed payloads carried `$why` for
  corrected invoices. `to_dict()` now leaves it out unless the caller asks,
  and only the CFO path, which joins overrides, asks.
- Corrected lines counted as at stake; capex was inside the `_relate`
  scope; the first year showed "+full spend" as a change; the visible
  driver rows did not tie to the change.

## Not tried

- Real Aito answers for any tenant (see above).
- Keyboard-only navigation and screen-reader labels beyond the month
  picker's `aria-label`.
- Very long vendor names at 390 px (they wrap; not checked for overlap).
- The full pass script is not committed: it reads stubs generated from
  the gitignored fixture, so it would not run in CI or from a clean
  checkout. The checks above are its content.

## Screenshots

`screenshots/cfo-spend/`: 01 the demo month, 02 lines, 03 why popup,
04 small tenant, 05 first month, 06 error (before fix), 08 phone viewport.

## Addendum 2026-12-22: the assistant panel

Same harness. The stubbed lines now go through the real `with_overrides`,
so the modes come from `src/assistant_modes.py`. The stub has one line in
each mode, and one corrected line.

| # | Scenario | Result |
|---|---|---|
| 21 | Panel lists "Would fix on its own: 1", "Would propose: 1", "Always a person: 1", "Stays quiet: 1" | pass |
| 22 | Panel states the bars (85%, 50%) from the payload, not hardcoded | pass |
| 23 | The corrected line's mode is "Stays quiet" | pass |
| 24 | A mode's reason is on hover: "Aito expects 5400 at 91%: at or above the 85% at which Form Fill fills the account without asking" | pass |
| 25 | All 22 earlier checks rerun against the new stub | pass (one check now expects two `?`: the stub has two flagged, uncorrected account lines) |

Not a page bug: the popup in `09-assistant-panel.png` reads
"20% × 4.1 = 91%". The stub's p was raised to 0.91 without changing its
factors. Real `$why` chains carry the normalising terms that make the chain
equal the probability.

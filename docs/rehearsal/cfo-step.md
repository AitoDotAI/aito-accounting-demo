# Rehearsal kit: the CFO step

**Internal, synthetic data only. Any figure used outside the repo (deck,
mail, page) needs Antti's OK.**

This kit is for rehearsing the optional CFO step of `docs/demo-script.md`
("CFO office: why spend moved"). It gives the exact clicks, what each
screen should show, and what to do when it shows something else. The
expected values are the ones from the local check on 23.12.2026 (v2.14.0,
CUST-0001 and CUST-0063 only). Shared Aito can differ, so run the re-check
below first.

## 1. Before rehearsing: the shared re-check (Antti, week of 4.1)

Nothing in this step has been asked of shared yet.
`scripts/recheck_cfo_shared.py` asks shared the questions the page asks,
and reports for each sentence of the script whether shared answers as
local did.

1. **Read the plan.** Sends nothing, opens no connection:

       uv run python scripts/recheck_cfo_shared.py

   It prints every request the run would send: at most 122, all
   `POST /_query` (10 reads, 6 `_relate`, 53 + 53 `_predict`). For each of
   the 8 checks it gives the sentence, the local answer, and what "same as
   local" means.

2. **Run it, once you approve the plan.** The run must not fall in
   08:00–10:00 Helsinki time; the script refuses that window.

       AITO_V2_ENV=<the env the demo uses> uv run python scripts/recheck_cfo_shared.py --run

   The script's client allows only `POST /_query`, so it cannot write,
   change a schema or optimize, even by a bug in the code it calls. Exit 0
   means every sentence holds on shared. Exit 1 lists each sentence that
   does not. Change those sentences before rehearsing them; do not say
   them as written.

## 2. Setup

- Follow "Before you start" in the demo script. The lift column is a v2
  `_relate`, so the server needs `AITO_V2_ENV`. Without it, every row of
  the *Unusual this month* column reads the same unavailable note.
- Open `/cfo/?customer_id=CUST-0001` with a laptop-wide window. A phone
  works too: below 640 px the lines stack (#129).
- **Developer view: see rough edge A before choosing.**

## 3. The click path

Amounts appear on screen in Finnish format (`€37 430,50`).

| # | Do | The screen should show | If it shows something else |
|---|---|---|---|
| 1 | Nav: **CFO office → Spend: why it moved**, with customer CUST-0001 | Subtitle `Operating spend · 2026-02 · … invoices`. Under the cards: "Opened on 2026-02, the latest month with at least 90% of its invoices coded." | Another month means the coded share moved on shared: re-check `default_month`. |
| 2 | Month picker (top right) → **2025-12** | Operating spend **€2 105 738,96**; vs 2025-11 **+€360 429,62**; the subtitle says 271 invoices. | Any difference: the rows on shared are not the fixture's. Stop and check the load; these are sums. |
| 3 | Read the **Margin, rolling 3 months** card | "Not shown: needs step-2 data (ADR 0034): …" | A number appears only if the step-2 books were loaded (#99). Then the script's line is wrong. |
| 4 | Why it moved → **Account group** (the first tab) | Materials and goods +€233 863,61; External services +€102 949,14; Other operating costs +€23 616,87. The lift column reads "by account: see the Account tab". | — |
| 5 | **Vendor** tab | EL Finance Oy +€156 936,16 ×1.2; Oy Finnish Medical Films Ltd +€130 172,42 ×1.1; Koy Tampereen Harjuntausta 12-14 ×1.2; Schuravleff Oy ×0.9; Orkla Suomi Finland Oy Ab ×0.9, all grey. Food Systems Oy shows **×0.8 in bold** (rough edge B). | A bold lift other than Food Systems: re-check `vendor_lifts`. Do not call it a finding unrehearsed. |
| 6 | Click **Oy Finnish Medical Films Ltd** | Card "Lines behind Oy Finnish Medical Films Ltd", "Checked the 25 largest of 33". **€37 430,50 at stake if nobody looks**, and "Would fix on its own: 2 (€37 430,50)". Two lines, INV-007976 (€19 513,00) and INV-002964 (€17 917,50), carry "GL code mismatch — uses 5100 (Toimitilakulut), expected 4600 (Rahti- ja kuljetuskulut)". | Other lines flagged, or different euros: re-check `medical_films`. |
| 7 | Click the **?** beside INV-007976's flag | "Why GL 4600?" at about 96%. **Rough edge A:** with developer view off, the vendor and category pattern (×5.7) is folded into "Other signals". | — |
| 8 | A third line is marked "corrected by a person; no explanation shown" (INV-000980) | That is by design: a corrected line shows no `$why`. | If it is missing, someone's correction on shared was undone. |
| 9 | Vendor tab → **AJ-Design Oy** | 3 lines flagged, **€47 353,99 at stake**, one under "Always a person". | Re-check `aj_design`. |
| 10 | **Do not click EL Finance Oy** | (Its lines all read "fits the pattern", which is a dull beat.) | — |
| 11 | Customer → **CUST-0063** (Tornio Solutions Group Oy) | Opens on 2026-02 with 6 invoices. The lift column reads "too few invoices to say", with "Fewer than 20 invoices this month: a lift from so few would be noise …" below. | Re-check `small_tenant`. |

## 4. Rough edges for the presenter

**A. The `$why` beat does not match the script outside developer view.**
On both flagged lines the strongest factor (×5.7) is one pattern:
vendor *and* category "logistics". With developer view off, any pattern
that includes `category` folds into "Other signals"
(`frontend/lib/why-display.ts`), so the "?" shows the 17% base and one
combined line, with no vendor. The script says "the vendor together with
its category points to 4600", which is only visible with developer view
on. Choose one, Antti:

- Turn developer view on for this beat (one checkbox, foot of the nav),
  and say why category shows.
- Reword the line to what the accountant view shows.
- Drop `category` from the anomaly `_predict` (T2, parked). The pattern
  would then rest on the vendor alone, but the flags and `$p` would
  change, so the step would need re-checking.

**B. Food Systems Oy reads "×0.8" in bold, while the note says ×0.8–×1.25
is grey.** Its lift is 0.78: outside the band, so it is bold, but it is
shown to one decimal. If asked: "0.78, just under the band; it is four
invoices." A display fix (show two decimals) is proposed separately. The
band itself is Antti's interim rule until `liftInterval` ships.

**C. Everything in sections 3 and 4 is local until the re-check passes.**
Shared pools 255 tenants. A `customer_id` condition is evidence, not a
boundary (ADR 0012), so flags and `$p` can move.

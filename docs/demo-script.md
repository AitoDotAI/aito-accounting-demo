# Demo script — Predictive Ledger (multi-tenant)

> Canonical 5-minute walkthrough.
> Start: `./do dev` then open http://localhost:8200.

## Before you start

1. `./do reset-data` has been run (data in Aito)
2. `./do precompute` has been run (writes per-customer JSON to
   `data/precomputed/`; views serve from disk in <50 ms)
3. `./do dev` started — server is ready in <1 s when precomputed
   data exists (cache warmup is skipped automatically)
4. Browser wide enough for **nav + main + Aito side panel**
5. Customer dropdown shows **CUST-0001** (the default: a real mix of
   rule-coded, predicted and flagged work; CUST-0000 is nearly all
   rules and has nothing for Aito to do) with a **green** "warm" dot.
   A browser that picked another customer before keeps it; open
   `/?customer_id=CUST-0001` to reset.
6. **Developer view** (checkbox at the foot of the nav, or `?dev=1`)
   is **off** for an accounting audience: no developer banner, no
   QUALITY section, and why cards show only the evidence an accountant
   would check -- `category`, raw amounts and bare numbers fold into one
   "Other signals" line, so the arithmetic still balances. Turn it on
   for a developer audience.

## The headline

> "Same Aito instance, 255 customers, 128K invoices in one shared
> table. Each customer's predictions scoped by `customer_id` in the
> `where` clause. No model training. No retraining. Add a row,
> predictions update instantly. Watch."

## Walkthrough (5 minutes, in order)

### 1 — Invoice Processing (default landing) [~60 sec]

**What to point out:**

- **The headline** — *"X/50 coded automatically, Y need review"*.
  Automatic means ≥ 0.85 confidence, and every count on the page uses
  that one threshold. Click **Coded automatically** to filter the
  table to those rows; click **Need review** to see the rest.
- **Sorted by due date** with red "Nd overdue" / amber "Due in Nd"
  labels. Accountants live in dates.
- **Source column** — `Rule` (mined per customer, blue),
  `Aito` (predicted, gold), `Review` (amber). Roughly 20–25% of
  invoices match a mined rule; the rest are Aito predictions.
- **Click any GL prediction** — top-3 alternatives appear with
  confidences. Click `?` next to it — `$why` factors show which
  vendor / amount tokens drove the prediction.

**What to say:**

> "These rules aren't hand-coded. The system mined them from this
> customer's history using `_relate`. Notice GL labels are realistic —
> 4400 Aineet ja tarvikkeet, 5300 Vakuutusmaksut — named the way your
> bookkeepers name them; the numbering is illustrative."

### 2 — Switch customer to show per-tenant scoping [~30 sec]

Click the customer dropdown. Search for "small". Pick **CUST-0254**
(16 invoices, small tier).

- The table changes completely — different vendors, different GL
  patterns.
- "Coded automatically" drops, "Need review" rises — small customers
  haven't accumulated enough history yet.
- The dot turns amber (cold cache) on first switch, then green.

**What to say:**

> "Same Aito table, same `_predict` operator, just `customer_id`
> changed in the where clause. Aito honestly reports lower confidence
> for the cold-start customer instead of pretending to know."

Switch back to **CUST-0001**.

### 3 — Smart Form Fill [~60 sec]

Click **Smart Form Fill** in nav.

- **Quick-start cards** at the top — recurring vendor templates with
  GL, approver, support count. Click one (e.g. *Investra Management
  Oy → 5300 Insurance*).
- All 7 fields fill in italic gold = "predicted, awaiting confirm".
- Click into one field, type something — instantly **confirmed
  green**, with a check icon. Tab through the rest to confirm them.
- Click `?` next to any prediction — `$why` tooltip shows the input
  features that drove this prediction with their lift values.
- Clear the form and type a vendor the tenant has never used, then
  **What was bought** = *Annual software licence renewal*. GL fills
  from the line text alone (6100 Software, ~78%) — the vendor-less
  case is where a lookup table has nothing to say.
- Click **Log submission** in topbar — green banner: "Logged 7 field
  decisions to prediction_log". Real audit table updated in Aito.

**What to say:**

> "Three states: empty / predicted / confirmed. The visual
> distinction matters — predicted-but-wrong silently shipping is the
> worst failure mode in form-fill. Tab confirms; Esc clears. Every
> field decision is logged so you can compute real accuracy from
> historical user behavior, not just self-reported metrics."

### 4 — Toggle "Data flow" [~30 sec]

Click the **Data flow** toggle in the topbar.

- Numbered gold badges appear next to UI elements.
- The Aito side panel shows a **Data flow on this page** section
  listing each numbered step: what the call produces, what the
  query looks like.
- Switch between Form Fill, Invoices, Matching — every page is
  annotated.

**What to say:**

> "Every claim on screen traces back to a specific Aito call. There
> are no hidden ML pipelines. If a number is wrong, you can see
> exactly which query produced it."

### 5 — Payment Matching [~45 sec]

Click **Payment Matching**.

- **Read it left to right: incoming payment → assigned invoice.** That
  is the direction of the decision — a payment arrives and has to be
  matched to one invoice in the open ledger. An invoice with no payment
  is simply unpaid, so only *payments* can show as unmatched.
- **The first six payments quote no reference number** — e.g.
  `DB-FIN KARDEX FINLAND OY`, just a payer name and maybe a date. That is
  the AP clerk's actual workload. Aito matches each one; the metrics
  count them as **Matched by Aito**.
- The first row's **why panel auto-expands** — the factors Aito used:
  payer-name and description token lifts, and amount proximity. A row
  matched by vendor rather than by Aito's own top candidate says so,
  naming the invoice Aito ranked, instead of borrowing that invoice's
  explanation.
- The last two rows quote a reference (`VIITE 468883814`) and show a
  grey **ref** badge: *matched by reference, no prediction needed*.
  They never reach Aito.
- The Aito confidence blends Aito's probability with an amount score,
  so the panel states that step rather than printing an equals sign
  between two unrelated numbers.

**What to say:**

> "When the payer quotes the reference number, matching is a lookup —
> we do that without Aito, like every AP system does. These six are
> the ones your clerk spends the day on: no reference, just a name.
> Aito's `_predict invoice_id` traverses the schema link from
> bank_transactions to invoices and ranks the open ledger by the
> payer's name, the description and the amount — one query, no
> separate matching model."

**If asked how good it is:** `./do eval-matching` scores the matcher
against ground truth rather than counting pairs produced, and reports
payments with and without a reference separately so lookups cannot
inflate the number (2026-09-28, v2-demo: 13/13 unreferenced payments
matched to the right invoice out of a 55-invoice ledger).

### 6 — Rule Mining + drill-down [~45 sec]

Click **Rule Mining**.

- Each row is a multi-field sentence, and rows come in two kinds (chip
  on the left: **GL code** or **Approver**) — Aito mines a rule set for
  each output an AP clerk codes, from intake inputs only:
  - **GL** — the capitalization rule: *"When vendor = 'Bronex Software
    Oy' AND amount_band = 'large', GL is 1600 (Capital Equipment) in 144
    of 145 — 99%."* A €15k server is an asset; a €200 cable is an
    expense — and Aito found the threshold.
  - **Approver** — the escalation rule: *"When vendor = 'Avarn Security
    Oy' AND amount_band = 'large', approver is Markku Heikkinen in 925
    of 925 — 100%."* The same vendor's smaller invoices route to a
    different signer; large ones escalate to the senior.
- Click any row → modal lists the invoices it fires on, every exception
  first in red, with exact totals that match the headline.

**What to say:**

> "This is the differentiator. Aito mines the multi-field rules a human
> would write — for *every* field they have to code, GL and approver,
> each predicted only from what's known when the invoice arrives. Notice
> it found amount thresholds: large IT purchases capitalize, large
> invoices escalate to a senior approver. Crucially it never uses the
> approver to predict the GL — those are both *outputs*, decided later,
> so a rule that leaned on one couldn't actually fire. Support is the
> exact historical count, auditable in the drill-down — not a model
> estimate. Strong ones are ready to promote."

> Aside for the technical buyer: the `$related` knob caps how many
> candidate fields Aito mines over, so this stays fast even as you add
> input columns — and tenant scoping is a nested `from`, so the numbers
> are this customer's, never the global table's.

### 7 — Quality / Predictions (close on accuracy) [~45 sec]

Turn on **Developer view**, then click **Quality** in nav, then
**Prediction quality**. (Skip this step for an accounting audience.)

- **Rules-only baseline** card: shows what you'd get with rules alone
  (low coverage, high accuracy within covered).
- **With Aito**: 100% covered, real `_evaluate` accuracy.
- Confidence-vs-accuracy table — derived from `_evaluate`, not made
  up. Use this to pick an auto-approve threshold.

**What to say:**

> "Rules cover the easy 25%. Aito covers the remaining 75% at
> *measured* accuracy from `_evaluate` cross-validation, not
> self-reported metrics. The confidence-vs-accuracy table is what
> a CFO uses to set the auto-approve threshold."

### Optional close — Override Patterns

Click **Governance → 2 · Review overrides**.

- Headline finding callout: *"Reviewers corrected gl_code to 4500 in
  14 recent invoices (lift 38× over baseline). This is a rule
  candidate."*

**What to say:**

> "Every human correction feeds back. `_relate` on the overrides
> table surfaces emerging patterns — these become tomorrow's mined
> rules. The system gets sharper as people use it. Zero retraining
> step."

### Optional — CFO office: why spend moved [~90 sec]

Click **Spend: why it moved** under *CFO office* (ADR 0033).

> **Status of the numbers.** The euro figures below are sums computed from
> the fixture. The Aito figures (the lifts, the flags, the `$why`) were
> checked on 23.12.2026 against a **local** v2.14.0 engine holding only
> CUST-0001 and CUST-0063. Shared Aito holds all 255 tenants, and a
> `customer_id` condition is evidence, not a boundary (ADR 0012), so the
> flags and `$p` on shared can differ. Re-check against shared before
> rehearsing. These figures are internal; none is quoted outside the demo.

- Pick **CUST-0001** (Ilmarinen Financial Oy Ab) and the month
  **2025-12**. Spend is up about 21% (+€360k) on 271 booked invoices.
  The page opens on the latest month with at least 90% of its invoices
  coded (2026-02 in the fixture) and says so under the cards. Later
  months are mostly still waiting for coding, so their spend is partial.
  Read the cards top down. Each says what kind of answer it is: the
  number is a sum, and the range is arithmetic from the tenant's own
  history. Neither is presented as an Aito prediction.
- **Margin, rolling 3 months** shows no number yet. It says it needs
  the step-2 books (sales, payroll, stock; ADR 0034), because a margin
  from costs alone would be invented. Say so and move on.
- **Account group** (the first tab) splits the change into materials
  and goods, external services and other operating costs. It is a sum
  only: the group is derived from the account, not stored in Aito, so it
  carries no lift and points to the Account tab.
- **Why it moved:** the euro column ranks the drivers. The *Unusual
  this month* column is Aito `_relate`, scoped to this tenant's booked
  invoices. In 2025-12 nothing is unusual: on the Vendor tab every lift
  is between ×0.78 and ×1.2, so the large changes are regular vendors
  billing more. Say that, and do not point at a lift as a finding.
- Click **Oy Finnish Medical Films Ltd** (the second row). Its 25
  largest lines are checked with `_predict`. Two are booked to 5100
  where Aito expects 4600, at about 95%: the assistant would fix them on
  its own, and **€37,430.50 is at stake if nobody looks** (not a
  saving). Open a line's `?` for its `$why`: the vendor together with its
  category (*logistics*) points to 4600.
  A third flagged line was corrected by a person, so it shows no `$why`.
- For the new-vendor case, click **AJ-Design Oy** (€0 last month, €47k
  this month). All three lines are flagged, **€47,353.99 at stake**, and
  one is a flag a person always looks at. Do not click the top vendor,
  EL Finance Oy: its lines all fit the pattern.
- Switch to **CUST-0063** (Tornio Solutions Group Oy). It opens on a
  month with 6 invoices, and the lift column reads *too few invoices to
  say*: below 20 invoices a month a lift is noise, and the page says so
  instead of inventing a driver.

Not in this view yet: revenue, cash, budget and consolidation. The
margin card is in place but waits for the step-2 books (ADR 0034).

## Common questions

**"How does Aito handle 1M+ records?"**
Aito's index makes `_search` and `_predict` O(log n) on the
constraint columns. Measured on this dataset (128K invoices,
warm connection): `_search` 20 hits ≈ 85 ms, `_predict` ≈ 120 ms,
`_relate` ≈ 80 ms — and the latency is flat across customer tiers
(CUST-0000 with 16K invoices is no slower than CUST-0254 with
125). For the hosted demo we precompute every read view at
build time, so per-customer browser latency is <50 ms.

**"What's the training time?"**
Zero. `_predict` queries the index at request time. Add a row, the
next prediction reflects it. No model, no pipeline, no retraining.

**"How is multi-tenancy actually enforced?"**
Every query includes `customer_id` in the `where` clause. Two
customers can use the same vendor and get different predictions
because Aito only looks at rows that match the where filter.
Single-table multi-tenancy — the hardest case to implement, the
most flexible at runtime.

**"Why mine rules at all if Aito predicts everything?"**
Rules are deterministic — predictable, auditable, fast. Aito covers
the long tail. Showing both side-by-side answers the SOX-compliance
question that mostly-ML systems can't.

**"What's the minimum data for cold-start customers?"**
CUST-0254 in this demo has 125 invoices and still produces useful
predictions — but with honest low confidence on novel vendors. In
the precomputed build, small-tier customers (< 1500 invoices)
deliberately ship with empty mined-rules and rule-performance —
the persona is "just signed up, no patterns yet." The Quality
view shows the cold-start vs warm-customer accuracy difference
directly.

---

## Appendix — running this demo on the Aito v2 API

The same walkthrough runs against Aito's **v2 API** (unified `_query`,
collections, and first-class environments) in a branched environment, without
touching the live v1 demo:

```bash
./do v2-build      # build the dataset as v2 collections in env `v2-demo` (idempotent)
./do precompute-v2 # compute the demo's views through v2 (once; see below)
./do dev-v2        # serve the demo against v2
```

`./do dev` (no `AITO_V2_ENV`) still runs the v1 path unchanged — no v2 code
executes unless the variable is set. See
[ADR 0017](adr/0017-aito-v2-migration.md).

### What changes in the demo

Steps 1–7 above are **identical on v2** and the numbers are comparable, with
three exceptions worth knowing before you present:

1. **Precompute it first.** v2 will not serve the shipped precomputed
   bootstrap — that JSON is v1-derived, and serving it would show numbers no v2
   query produced. So without a v2 precompute, the first load of a heavy view
   computes live: 15 s for the quality overview, up to ~4½ min for payment
   matching. `./do precompute-v2` does that pass and writes to its own
   namespace (`v2:` keys, `data/precomputed/v2/`), leaving the v1 output alone.

   Measured on CUST-0000 with `./do verify-demo`, one pass takes each heavy
   view from 16–276 s to **effectively zero**:

   | view | cold | precomputed |
   |---|---|---|
   | `matching/pairs` | 254–276 s | 0.0 s |
   | `quality/predictions` | 123 s | 0.0 s |
   | `rules/candidates` | 112 s | 0.0 s |
   | `anomalies/scan` | 37–56 s | 0.0 s |
   | `formfill/templates` | 21 s | 0.0 s |
   | `quality/overview` | 16–53 s | 0.0 s |

It costs ~5–8 min per tenant (measured: 5 tenants in 22 min at
   `--workers 2`), so precompute the tenants you plan to show rather than all
   255 — `./do precompute-v2 --limit 5 --skip-existing --workers 2` covers the
   five largest, which is the demo path plus room to switch. **Switching to a
   tenant you did not precompute still hits a cold path mid-demo.** Check
   before presenting with `./do verify-demo`, which flags any step slow enough
   to read as broken.

2. **Step 6 (Rule Mining) gets better on v2, and it's worth saying so.** v2
   mines a richer ruleset from the same data — **41 candidates / 34 strong /
   +77.2% coverage**, against v1's 14 / 9 / 44.3%. Same headline rules, plus
   refinements v1 missed (e.g. the Bronex rule tightens from 144/186 to 144/145
   once `amount_band = large` is added to the conjunction).

3. **Step 7 (Quality) — the metrics are comparable again.** This used to carry a
   warning: v2 computed `baseAccuracy` over the whole collection rather than the
   evaluated tenant, inflating the displayed gain, and its `meanRank` was
   1-based where v1's was 0-based. **Both were fixed in core on 2026-08-31**
   (rev `38a234a6`), re-measured on the demo's own 50-row evaluation: v1 `0.44`
   vs v2 `0.4680` baseline, `meanRank` `0.1` on both. The small baseline delta
   is a sampling convention (v1 measures the base rate on the test sample, v2 on
   the training population) — say that if asked, and quote the numbers as they
   stand. Details in [the verification report](verification/aito-v2-ui.md) (D5).

### What is not on v2 yet

**The help drawer (step: Help / "Ask" panel) still runs on v1.** It was blocked
on a core issue — v2's `recommend` silently dropped disjunctive filters on
linked fields, which would have broken the demo's per-tenant article
eligibility. **That was fixed on 2026-08-31** (rev `38a234a6`) and the drawer's
own query now returns correctly-scoped results on v2, so this is ordinary
migration work rather than a blocker; the code just hasn't been switched yet.
Everything else — invoice processing, form fill,
payment matching, anomaly detection, rule mining, and the quality dashboard —
runs on v2.

# 0037. Consolidating entities with different charts of accounts and currencies

**Date:** 2026-12-22
**Status:** proposed (design and data plan only; build after 15.1, ready
for Tue 2.2)

## Context

The second prospect for this demo, an "AI CFO" service whose three group
customers start in January, named consolidation its top priority. Their
pains, in their words:

1. Mapping each entity's chart of accounts into one group structure,
   across Fortnox, Abacus and Xero.
2. Recognising intercompany transactions and their type, and matching the
   two sides.
3. Explaining differences against a tolerance.
4. Daily currency rates.

ADR 0036 consolidates groups whose members share one chart and one
currency. Real groups do not. This ADR extends it to members that keep
books in different systems, under different national charts, in different
currencies.

**What is Aito's case and what is not** (CPO scope call, 22.12):

- (1) and (2) are prediction and matching problems, so they are the demo.
  (2) builds on ADR 0036's measured hybrid.
- (3) is root cause over the matched pairs, with Phase 1's `_relate`
  machinery (ADR 0033).
- (4) is data, not a prediction: a published daily rate table, labelled as
  such on screen.

## Sources, and what is verified

| What | Source | Status |
|---|---|---|
| Swedish chart (Fortnox uses BAS) | BAS-intressenternas Förening, *BAS kontoplan 2026* (bas.se/kontoplaner, PDF v2) | **Verified** 2026-12-22: classes 1-8 as published, and accounts read from the PDF: 1510 Kundfordringar, **1560 Kundfordringar hos koncernföretag**, **1660 Kortfristiga fordringar hos koncernföretag**, 2440 Leverantörsskulder, **2460 Leverantörsskulder till koncernföretag**, 3001 Försäljning inom Sverige 25 % moms, 3106 Försäljning varor till annat EU-land, **3562 Fakturerade kostnader till dotterföretag**, 4010 Inköp av handelsvaror i Sverige, 5010 Lokalhyra, 6110 Kontorsmateriel, 6212 Mobiltelefon, 6540 IT-tjänster, 7010/7210 Löner, 8410 Räntekostnader |
| Swiss chart (Abacus; the usual chart is the Swiss SME chart, *Kontenrahmen KMU*) | *Schulkontenrahmen KMU* (Mattle, Helbling, Pfaff; "Schweizer Kontenrahmen KMU: Offizielle Schulversion"), published on the federal SME portal: kmu.admin.ch/dam/de/sd-web/Q2HAXEngBfiW/schulkontenrahmen-kmu.pdf | **Verified** 2026-12-22 from the PDF's text: classes 1 Aktiven, 2 Passiven, 3 Betrieblicher Ertrag aus Lieferungen und Leistungen, 4 Aufwand für Material, Handelswaren, Dienstleistungen und Energie, 5 Personalaufwand, 6 Übriger betrieblicher Aufwand, 7 Betrieblicher Nebenerfolg, 8 Betriebsfremder … Aufwand und Ertrag, 9 Abschluss. Accounts: 1020 Bankguthaben, 1100 Forderungen aus Lieferungen und Leistungen (Debitoren), 1480 Beteiligungen, 2000 Verbindlichkeiten aus Lieferungen und Leistungen (Kreditoren), 3200 Handelserlöse, 3400 Dienstleistungserlöse, 4000 Materialaufwand Produktion, 4200 Handelswarenaufwand, 4400 Aufwand für bezogene Dienstleistungen, 5000 Lohnaufwand, 6000 Raumaufwand, 6300 Sachversicherungen …, 6400 Energie- und Entsorgungsaufwand, 6500 Verwaltungsaufwand, 6570 Informatikaufwand inkl. Leasing, 6600 Werbeaufwand, 6900 Finanzaufwand. **This version has no dedicated accounts for amounts owed by or to group companies** (only 1480 Beteiligungen), unlike BAS: the Swiss entity's intercompany lines sit in 1100/2000, which makes recognising them harder, as it is in practice. Accounts below this level are customisations, labelled as such. |
| UK chart (Xero's default chart) | Xero Central, *Default chart of accounts (UK)* | **Not verified** (2026-12-22). The article returned no chart text to a fetch or to a rendered browser. Xero's guide shows the chart as an image, and its glossary gives an illustrative chart it says is not the default. The API spec's examples are US demo data. What closes the gap: an export of a Xero UK demo company's chart (Accounting → Chart of accounts → Export), cited as "Xero UK demo company, exported <date>". That needs a Xero login. Until then the UK entity is not generated, and the screen states the gap. |
| Daily rates | ECB, euro foreign exchange reference rates, `https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip` | **Verified:** GBP, SEK and CHF against EUR, published around 16:00 CET each working day. The ECB states the rates are "published for information purposes only", so the page labels them as reference rates, not transaction rates. |

No account, code or name enters the generator until its row in this table
says verified. A gap that cannot be closed is stated on screen.

## Decision

### The group

One synthetic group, shaped like the prospect's customers:

- **A Swedish parent** on Fortnox, BAS chart, SEK.
- **A Swiss subsidiary** on Abacus, Swiss SME chart, CHF.
- **A UK subsidiary** on Xero, Xero default chart, GBP.

Group reporting is in EUR, under one **group chart** of about 30 lines:
revenue, cost of goods, external services, personnel, other operating
costs, depreciation, financial items, intercompany receivables and
payables, cash. Each entity keeps its own chart as a real export would,
with local customisations: sub-accounts a company added ("6541
Molntjänster"), renamed accounts, and a few accounts used for the wrong
thing.

### 1. Mapping charts of accounts (Aito)

**Question:** given an entity account (its number, its name as text, its
system, its class digit, and its usage: debit or credit balance, typical
counterparties), which group account does it map to?

- **Query:** `_predict group_account`, with `where` built from the entity
  account's fields, on a table of already-mapped accounts.
- **History:** the mappings an accounting firm already holds for its other
  client entities on the same three systems. It is generated, with names
  and customisations varied per entity, from the verified charts.
- **Test:** a held-out entity's whole chart, mapped with no history of its
  own.
- **The screen:** shows each mapping with its `$p` and `$why` ("6541
  Molntjänster maps to Other operating costs: other entities' 65xx IT
  accounts did, 94%"). Below a gate it asks a person.

The gate's value is not set here. A pre-registered measurement sets it, as
ADR 0036 did for intercompany matching.

### 2. Recognising and matching intercompany lines (Aito)

- **Recognition:** is a line intercompany, and of which type (management
  fee, goods, cost recharge, loan interest)? Signals: the counterparty's
  registration number or name against the group's members; the account
  (BAS 1560/2460/3562 are intercompany by definition); the line's text.
  This is `_predict` of the type over entity lines, with "not
  intercompany" as one value.
- **Matching:** ADR 0036's measured hybrid (the rule proposes, Aito gates)
  extended across currencies. Amounts are compared in EUR, at the ECB rate
  of each side's own booking date. The pair features gain an FX band: the
  difference that remains after conversion.

### 3. Explaining differences (Phase 1's root cause)

A matched pair that differs beyond the group's tolerance is a difference.
Its likely reason (timing, amount, FX rate date, type mismatch) comes from
the pair's own fields. Across the month, `_relate` over the differences
says which entity, type or counterparty they cluster in, with the same
scoped `$on` pattern as ADR 0033.

### 4. Currency (data, not a prediction)

The ECB's daily reference rates, loaded as a table. Each conversion on
screen names the rate and its date. A missing rate (a weekend or TARGET
holiday) uses the last published rate before it, and the screen says
which.

### Realistic data, planted only to verify

The intercompany pairs are real-shaped, generated by stated processes:

- **Booking lag**, so pairs cross month ends.
- **FX differences**, from each side's own rate date.
- **Type mismatches:** a fee booked as goods on the buyer side.
- **Partial bookings.**
- **Lines booked to a non-intercompany account by mistake.**

Every rate without a published source is a named assumption, as in ADR
0036. A test fixture plants a known mismatch of each kind to verify the
view finds it. Nothing planted is shown as a finding.

## What the evidence supports, and the demo's order (2026-12-22)

- **Chart mapping.** Three pre-registered probes on generated charts
  (`docs/notes/coa-mapping-result*.md`): Aito beats a two-digit rule but
  not a fair BM25 name rule. The best Aito shape is the query without the
  account number plus `$knn` on the name. Mapping is therefore a
  **supporting step** in the demo: suggestions with `$p` and `$why`,
  low-`$p` names for a person, and **no comparative claim**. A real mapped
  chart is the re-test.
- **Lead the consolidation story with what is measured:**
  - intercompany recognition and matching, including the Swiss entity,
    whose chart has no intercompany accounts (ADR 0036, result 2: the rule
    proposes, Aito gates);
  - explaining the differences with Phase 1's root cause.

## Aito usage

- `_predict group_account` (new query on a new table). Its shape is probed
  first in the probe workflow (prime directive 3), and its accuracy and
  gate are pre-registered before being measured.
- `_predict` of the intercompany type (new). Probed and pre-registered the
  same way.
- The intercompany pair hybrid (`src/ic_matching.py`, measured), with an FX
  feature added. That is a new pre-registration, because the feature set
  changes.
- `_relate` with `$on` over the differences (verified pattern, ADR 0033).

## Acceptance criteria

- A user can open the group, see each entity's chart mapped to the group
  chart, with `$p` and `$why` per mapping, and the mappings below the gate
  marked for a person.
- A user can see the intercompany lines recognised per entity, with their
  type, and the pairs matched across currencies, each with its rate and
  rate date.
- A user can see the differences beyond the tolerance with their likely
  reason, and where they cluster.
- Every source row above is verified before its data is generated, or its
  gap is stated on screen.
- Each new Aito query has a probe run and a pre-registered measurement.
  None is presented as a win without one.

## Plan to 2.2

1. Verify the Swiss and UK charts, or record the gaps (before generating).
2. Write the generator for the three entities, the mapping history and the
   intercompany lines, behind tests. Loaded nowhere.
3. Probe and pre-register the COA-mapping query and the intercompany-type
   query on synthetic rows in CI.
4. After 15.1: the view, behind tests, then an adversary pass.

### Progress (2026-12-23)

- **Rates:** `src/fx_rates.py` over an ECB extract
  (`data/sources/ecb_reference_rates.csv`): each conversion names its rate
  and date, a holiday carries the last published rate and says so, and a
  date outside the table is an error.
- **Entities and intercompany lines:** `data/cross_border_group.py`
  generates the Swedish parent (BAS, SEK) and the Swiss subsidiary (KMU,
  CHF) for 2025: 49 intercompany pairs among 487 ledger lines, using only
  verified accounts. The Swiss side's intercompany lines sit on 1100/2000
  with its third parties. The processes and their rates are named
  assumptions. Loaded nowhere.
- **Comparing a pair:** `src/ic_currency.py` splits a pair's EUR difference
  into the amount the sides disagree on and the part due to the two rate
  dates.
- The UK entity stays ungenerated until its chart is verified.

## Out of scope

- Eliminating investments in subsidiaries against equity, goodwill and
  minority interests.
- Hedge accounting, and translation of the balance sheet at closing rate
  versus the P&L at average rate. The view converts at each transaction's
  date rate and says so.
- Connecting to Fortnox, Abacus or Xero: the data is shaped like their
  exports, not read from them.

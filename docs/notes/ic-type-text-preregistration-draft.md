# Draft registration: the intercompany type with realistic line texts

**Status: DRAFT, 2026-12-23.** Not frozen, nothing run. It follows
`ic-recognition-result.md` (run 51270021764). There, the generator's
templated texts let a fixed keyword map read every line's type, so arm T
measured the generator, not the problem. Antti freezes the bars before any
code is written.

## What is documented, and what is not

A search on 2026-12-23 found **no public dataset of intercompany invoice
line texts**, in English, German or Swedish. What is documented is the
vocabulary, and where line texts come from:

- **Where texts come from.** In ERP intercompany billing, the line text
  usually comes from a configured item, not free typing. Infor documents a
  "Recharge Item Description" field on intercompany billing lines
  ([Infor, intercompany billing](https://docs.infor.com/ifsm/2026.x/en-us/ifsmolh/ifsmidmug/hjm1571315065370.html),
  [recharge items](https://docs.infor.com/ifsm/2026.x/en-us/ifsmolh/ifsmfinsetupag/mro1473278460840.html)).
  **So each group words its lines its own way, consistently within the
  group.**
- **German terms:** *Konzernumlage* (a group allocation, charged by
  allocation keys) and *Weiterbelastung* (passing a cost on), in
  [Haufe, Umlageverträge](https://www.haufe.de/id/beitrag/umlagevertraege-abc-intstr-HI3707634.html)
  and [MTR Legal on Kostenumlagen](https://www.mtrlegal.com/magazin/konzerninterne-kostenumlagen-in-der-umsatzsteuer/).
- **Swedish terms:** "management fee" is used as is in Swedish practice,
  for charging management costs within a group
  ([FAR Online, Rätt skatt: Management fee](https://www.faronline.se/dokument/rs_managementfee/)).
  *Vidarefakturering* means re-invoicing.

**What is not documented:** how often each wording, abbreviation or
language occurs. Every such rate below is an **assumption**, named as one.
Only real lines can settle them. The prospect revisits in February;
anonymised intercompany lines from its customers' Fortnox and Abacus
exports would turn this into a measurement of the problem, and are worth
asking for.

## Proposed text process (rates are assumptions)

Each group draws its own **item description per type** once. It is used
for most of that group's lines, as configured items would be:

- **Language:**
  - the seller's (50%);
  - English (35%);
  - the buyer's (15%).
- **Wording:** drawn from a vocabulary of at least 4 phrasings per type
  and language, each from the sources above, e.g.:
  - management fee: "Management fee", "Konzernumlage",
    "Managementgebühr", "Koncernavgift ledning";
  - cost recharge: "Weiterbelastung", "Vidarefakturering", "Recharge",
    "IT-Kosten Weiterbelastung".
  "Koncernbidrag" is excluded: it is a group contribution, not a fee.
- **Abbreviation (25% of groups):** "Mgmt fee", "MF", "Konz.uml.",
  "Vidarefakt.", "IT lic.".
- **Free text instead of the item (20% of lines):** a clerk's own words,
  drawn from a second, smaller vocabulary.
- **No type word at all (15% of lines):** "Faktura F12345", "Rechnung
  RE-2025-1234", "Q3". The type then shows only through the account, the
  amount and the counterparty.
- **Period formats:** "2025-09", "Sep 25", "09/2025", "Q3/2025".

## Arms (same data plan, split, leakage rules and power rules as the frozen note)

- **TA:** the most common type for the entity and account.
- **TK-fixed:** a keyword map built from the documented vocabulary,
  written before the run.
- **TK-learned:** a fair, data-driven rule. Each token's majority type in
  history is learned; a line takes the type of its most confident known
  token, else TA. This is the rule a team would build by looking at its
  own data, so Aito must beat it, not just a fixed list.
- **Aito:** `_predict true_ic_type`, as in the frozen note. Pooled history
  is primary; tenant-isolated is descriptive.

The best rule is chosen on the test set.

## Prediction, stated now

- TK-learned recovers most of the per-group wording.
- Where the line has **no type word**, every keyword rule falls back to
  TA. Aito can combine account, amount band, counterparty and period
  across groups.
- If Aito wins anywhere, it is there: about 15% of lines, so roughly 45
  per entity in the test set.
- **We do not predict a win overall.**

## Bars (to propose to Antti; the frozen note's form)

- **Aito beats the best type rule:** ≥ 5 points, Holm-adjusted McNemar
  p < 0.05, on both images, with at least 8 discordant lines.
- The "no type word" lines are reported **as their own primary arm**, as
  the place where judgement could matter. The power rule applies: about
  45 lines per entity can only decide an effect of about 20 points.

## Not changed

Matching (arm M) and the hybrid result stand as measured. This draft does
not re-run them.

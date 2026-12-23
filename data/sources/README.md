# Published sources for generated data

Each file here is an extract from a public source. Generated data that
claims to be realistic reads its parameters from these files, so a reader
can check every figure against the original (ADR 0034).

## `statfin_13vx_financial_statements.csv`

Statistics Finland (Tilastokeskus), *Yritysten tilinpäätöstiedot
(yritysyksikkö)*, StatFin table 13vx:
https://pxdata.stat.fi/PxWeb/pxweb/fi/StatFin/StatFin__yrti/13vx.px

- Retrieved 2026-12-22 with the PxWeb API query in
  `statfin_13vx_query.json` (POST it to
  `https://pxdata.stat.fi/PxWeb/api/v1/fi/StatFin/yrti/13vx.px`). The table
  was last updated 2026-10-01.
- Rows: year (2023, 2024) × industry (TOL 2008) × size class (`sme` =
  EU size classes 0-3, `large` = 4).
- Columns ending `_pct` are the published amount divided by published
  turnover (*liikevaihto*), as a positive percentage. `ebitda_pct` is the
  published *Käyttökate-%* as is. `financial_assets_pct_of_turnover` is
  *Rahoitusomaisuus yhteensä* divided by turnover.
  `inventory_days_of_materials` is *Vaihto-omaisuus yhteensä* divided by
  *Aine- ja tarvikekäyttö*, times 365 (ADR 0035). It includes work in
  progress, so service rows read high.
- Industry C (manufacturing) has no 2024 rows, and M69 SME has none for 2024,
  in the published table.
- License: StatFin open data, CC BY 4.0. Attribution: Tilastokeskus,
  yritysten rakenne- ja tilinpäätöstilasto.

## `statfin_turnover_index.csv`

Statistics Finland monthly turnover indices (2021=100), original
(unadjusted) series, 2022M01-2025M12, used for each industry's monthly
seasonality (ADR 0034):

- Trade, *Kaupan liikevaihtokuvaaja*, StatFin klv/14kr: G, G47
- Services, *Palvelualojen liikevaihtokuvaaja*, StatFin plv/14k7: H, I56,
  J62, M702, M71, and H_I_J_L_M_N_R_S (services total)
- Construction, *Rakentamisen liikevaihtokuvaaja*, StatFin rlv/14lz: F
- Manufacturing, *Teollisuuden liikevaihtokuvaaja*, StatFin tlv/14ms: C, D

Retrieved 2026-12-22 with the queries in
`statfin_turnover_index_queries.json` (one per table, POSTed to
`https://pxdata.stat.fi/PxWeb/api/v1/fi/StatFin/<table>.px`). The tables
were last updated 2026-11-30 (klv, plv) and 2026-12-10 (rlv, tlv). Same
license and attribution as above.

## `statfin_13w9_group_companies.csv`

Statistics Finland, *Konserniyritykset (oikeudellinen yksikkö)*, StatFin
table 13w9: companies, turnover and staff, all and group members, 2024,
for all industries (SSS) and sections C, F, G, H, J, M. Retrieved
2026-12-22 with `statfin_13w9_query.json` (table updated 2025-12-19).
Used for how much of a population sits in groups (ADR 0036). Same license
and attribution as above.

## `charts/bas_2026_subset.csv`

43 accounts quoted from **BAS kontoplan 2026** (BAS-intressenternas
Förening), the chart Fortnox uses: `https://www.bas.se/kontoplaner/`,
spreadsheet `BAS_kontoplan_2026_v2.xlsx`, retrieved 2026-12-22. Only the
accounts the generator uses are quoted (numbers and names exactly as
published; one embedded line break normalised to a space). They include
the group-company accounts 1560, 1660, 2460 and 3562 (ADR 0037).

## `charts/kmu_school_subset.csv`

42 accounts quoted from **Schulkontenrahmen KMU** (Mattle, Helbling, Pfaff;
"Schweizer Kontenrahmen KMU: Offizielle Schulversion"), published on the
federal SME portal:
`https://www.kmu.admin.ch/dam/de/sd-web/Q2HAXEngBfiW/schulkontenrahmen-kmu.pdf`,
retrieved 2026-12-22. Names are as printed. Two were wrapped across lines
in the PDF and were rejoined from the printed continuation line (1180,
6800). Two more (6900, 6950) were missed by the text extraction and were
read from their printed lines. This version has no accounts for amounts owed by
or to group companies (ADR 0037). Where the chart gives alternatives per
legal form, the company-limited-by-shares variant is used.

## `ecb_reference_rates.csv`

European Central Bank, *Euro foreign exchange reference rates*, the full
history file https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip,
retrieved 2026-12-23 (last row 2026-12-22).

- Extract: SEK and CHF per 1 EUR, as published, for 2023-12-01 to
  2026-02-27 (571 working days), widened on 2026-12-23 for the two-year
  set of the intercompany pre-registration. Days without a rate (weekends, TARGET
  holidays) are not in the file; `src/fx_rates.py` uses the last rate
  published before them and says so.
- The ECB publishes these rates "for information purposes only", so the
  demo calls them reference rates, not transaction rates (ADR 0037).
- Reuse: ECB statistics may be reused with the source acknowledged.

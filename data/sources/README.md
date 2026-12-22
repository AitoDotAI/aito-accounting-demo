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
- Industry C (manufacturing) has no 2024 rows, and M69 SME has none for 2024,
  in the published table.
- License: StatFin open data, CC BY 4.0. Attribution: Tilastokeskus,
  yritysten rakenne- ja tilinpäätöstilasto.

# Ops – The Business Operations Suite

Build a CubeSat – the tools that turn hardware into shipped product: what a batch should cost, what was spent and what is in stock, whether each unit is good, and how a paid order becomes a parcel. The suite concept of 2026-07-06 describes four engines over one PostgreSQL store with two run modes, standalone (an engine's own notebook) and orchestrated (one web app with every engine behind a common index). Files are imports and exports, never a second live copy.

| Directory | What it is | Version |
| :-- | :-- | :-- |
| [`../lib/bac-suite-db`](../lib/bac-suite-db/) | The shared layer: `bac.items`, `bac.catalog`, config, SKU scheme, `bac-db` | v0.3.0 |
| [`bac-pricing`](bac-pricing/) | Pricing engine: BOM cost rollup and price derivation, notebook, the `pricing` schema | v1.7.0 |
| [`bac-suite`](bac-suite/) | The orchestrated shell, `bac-suite` | v0.2.2 |

Inventory and spending, quality control and fulfillment follow as engines of their own, each registering its tables and its notebook through the two entry-point groups `bac_suite.engines` and `bac_suite.apps`.

## 1. Getting Started

```sh
uv run bac-db --init              # backend, data directory, DSN (writes ~/.config/bac/bac-suite.toml and <data_dir>/.env)
cp ops/bac-pricing/examples/* ~/bac/ops-data/
uv run bac-db migrate             # schemas and tables
uv run bac-db import pricing      # the data files into the database
uv run bac-pricing                # the pricing notebook, standalone
uv run bac-suite                  # the orchestrated shell on http://127.0.0.1:2718
```

Without Postgres, answer `files` to the backend question: the engines then read and write the data directory directly. The example data under `ops/bac-pricing/examples/` is Build a CubeSat's own set, published deliberately; replace it with yours.

Two network calls happen at run time: the notebooks load their fonts from Google Fonts, and the pricing notebook's "Sync FX" button fetches exchange rates from frankfurter.dev. Nothing else leaves the machine. Marimo has no authentication: `--host 0.0.0.0` exposes an editable notebook to the network, and both launchers say so.

## 2. Version History

| Version | Date | Change |
| :-- | :-- | :-- |
| 0.39.0 | 2026-12-26 | `bac-pricing` v1.7.0: room for the whole SKU list. A part sold on its own is priced from its quote, an item without a quote shows no price, the notebook's BOM views leave out what has no BOM, and a SKU used by two items is reported. The Dev Kit price does not move. |
| 0.38.0 | 2026-12-26 | `bac-suite-db` v0.3.0: the SKU parser on Tooling Guide 0.28 – the pack variant (`<N>pack`, N from 2 up, last in the order) and the size `xs`. `bac-pricing` v1.6.1: validation through it, `SCHEMA.md` §6 on 0.28. |
| 0.33.0 | 2026-12-10 | `bac-suite-db` v0.2.0: the SKU parser on the approved SKU spec – closed cat, sub and variant lists, no dots in names. `bac-pricing` v1.6.0: validation through it, `SCHEMA.md` §6 on the spec, the example EPS main board SKU at v2r4. |
| 0.28.0 | 2026-11-28 | Guides alignment (step 2g): `bac-pricing` v1.5.0 – labels in Title Case, American spelling, the engine's names included (`labor_minutes_per_unit()`, `CostRollup.labor`, `PriceResult.realized_margin`); no figure moves, CSV columns and database schema unchanged. Headings on this page in Title Case. |
| 0.16.2 | 2026-10-24 | `bac-pricing` v1.4.2: the notebook's chart text and axes defer to marimo's vega theme, one series palette on both surfaces. |
| 0.16.1 | 2026-10-24 | `bac-suite-db` v0.1.1: `bac-db import` on the `files` backend validates and stops with a note instead of asking for a database. |
| 0.14.0 | 2026-10-09 | `bac-pricing` v1.4.1 (the notebook's muted gray on the AA values of the shared tokens) and `bac-suite` v0.2.1 (the index page on `tokens.css`). |
| 0.10.0 | 2026-10-07 | Written with the suite's arrival in bac-utils (root 0.10.0): the shared layer, the pricing engine and the shell. |

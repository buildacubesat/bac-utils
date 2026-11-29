# BAC Antenna Visualizer

A marimo notebook that shows how an antenna's characteristics move when its geometry moves. It reads a *sensitivity pack* – the set of simulations `bac-antenna pack` writes for one antenna, one parameter varied at a time around the nominal design – and puts a slider on every axis. The 3D geometry is rebuilt from the optimizer's model at every slider position; the numbers, S-parameters, gain and axial ratio, pattern cuts, the 3D pattern and the field planes follow by interpolating between the neighboring simulated cases along the axis you moved. A sensitivity table gives the slope of each quantity per unit of each parameter and how straight that line is.

Views: reflection and coupling, a Smith chart of one probe with the impedance at the band edges and center, gain and axial ratio versus frequency, pattern cuts, the 3D pattern, the electric field on the dumped planes in 3D, and the geometry in 3D.

Part of Build a CubeSat's [bac-utils](https://github.com/buildacubesat/bac-utils) (`notebooks/bac-antenna-visualizer/`), next to its four sibling notebooks and to [bac-antenna-optimizer](../../tools/bac-antenna-optimizer/), which makes the packs. The notebook itself runs locally and has no hosted copy; a frozen demo snapshot of it runs in the browser from this repository (§6).

## 1. Run

```bash
cd ~/bac/bac-utils && uv sync --inexact --all-packages       # once; the optimizer is a workspace member
cd notebooks/bac-antenna-visualizer
uv run marimo edit --no-sandbox bac_antenna_visualizer.py   # or `uv run marimo run …` for the app view
uv run python -m unittest discover -s tests                 # headless checks; no FDTD data needed
```

`--no-sandbox` keeps marimo in the workspace environment. Without it marimo offers to build a sandbox from the notebook's inline metadata; that works too (the metadata names the optimizer as a path source), but it builds a second environment for nothing.

## 2. Where It Finds Packs

At start the notebook looks, in this order, for pack folders and pack zips:

1. the folders named in `BAC_ANTENNA_PACKS` (colon-separated; each may be a pack, a folder of packs or an antenna folder);
2. its own `packs/` folder (gitignored – drop release zips there);
3. the antenna folders of a bac-hardware checkout next to bac-utils (`../../../bac-hardware/rf/antenna/*/generated/sensitivity*` and `*-pack.zip`, relative to the notebook).

Every pack found appears in the dropdown under Other Packs, in that order. A path or URL of a pack folder or pack zip, or an uploaded zip, loads too – a release asset URL works directly. The status line under Control Panel says which pack is loaded and from where.

With bac-hardware checked out next to bac-utils, the S-band packs are found without any setup as soon as they have been generated there.

## 3. Packs

A pack is what `bac-antenna pack design/sensitivity.toml` writes into an antenna folder's `generated/sensitivity*/`, and with `--zip` also as `<name>-pack.zip` beside it:

| file | content |
|---|---|
| `pack.json` | axes, levels and the case behind each, nominal case, bands and targets, provenance (source, release, tool version) |
| `cases.csv.gz` | one row per case: parameters, axis values, band metrics, resonance, load fraction, pattern summary |
| `sweeps.csv.gz`, `samples.csv.gz` | S-parameters (including the complex probe reflection) and broadside gain/AR versus frequency |
| `cuts.csv.gz`, `sphere.csv.gz` | pattern cuts and the full sphere at band center |
| `efield.csv.gz` | \|E\| on each dumped plane, resampled, for the cases run with field dumps |
| `models.json` | geometry primitives per case |
| `config.toml`, `design.json` | the nominal antenna, from which the live geometry is rebuilt |

Packs are not tracked in git; the pack zip attached to the antenna's release is the archival copy, and a checkout regenerates them from the antenna folder's runs. To refresh the S-band packs:

```bash
cd <bac-hardware>/rf/antenna/s-band-cross-patch
uv run --project <bac-utils>/tools/bac-antenna-optimizer --extra report bac-antenna pack design/sensitivity.toml --zip
uv run --project <bac-utils>/tools/bac-antenna-optimizer --extra report bac-antenna pack design/sensitivity-2400.toml --zip
```

Axes are defined in the antenna's `design/sensitivity*.toml`: each axis names the design parameters (`params`) or the config key (`set`) it moves, its levels, and any extra overrides its runs need (`also`); `ignore` lists config keys a run may change without counting as a different antenna; `source` and `release` are shown in the status line. Levels without a run are written to a sweep plan.

## 4. Glossary

Technical terms in the notebook link to the CubeSat Resources glossary (`cubesat-resources.space/references/glossary/#<slug>`). Slugs used that the glossary does not carry yet, to be added: `resonance`, `realized-gain`, `impedance-matching`, `hybrid-coupler`, `smith-chart`, `boresight`, `radiation-pattern`, `beamwidth`, `fdtd`. `axial-ratio` exists.

## 5. What It Is Not

Every number between simulated levels is a linear interpolation along one axis. With several sliders off nominal the headline numbers add the single-axis changes and say so; interactions are not modeled, and the charts follow the axis moved furthest. For the combined case, simulate it – the optimizer takes the same config and design.

## 6. Demo for molab

`demo/bac_antenna_visualizer_demo.py` is a frozen snapshot of the notebook that runs in the browser without the optimizer: [bac.page/molab-antenna-viz-app](https://bac.page/molab-antenna-viz-app) opens it in app mode on marimo.app, ready to use, and [bac.page/molab-antenna-viz](https://bac.page/molab-antenna-viz) as a notebook in [molab](https://molab.marimo.io)'s editor; both read the file from this repository's `main` branch, so there is no copy to keep in step (an upload of the file works too). The demo finds packs beside itself (also in a `packs/` subfolder, the working directory and the file's own folder) and otherwise fetches the two Build a CubeSat S-band packs from `demo/packs/` in this repository through the browser's `fetch` – a local copy always wins over the download. A path, a zip URL or an upload under Other Packs works too. Two things differ from the tracked notebook:

- **Geometry from the pack.** Instead of rebuilding the model live from the optimizer, the demo takes the stored models in `models.json`: at a simulated level the case's own model, between two levels a straight-line blend of the two neighboring models along the axis moved furthest – the same rule the charts use. For dimensions that move the primitives linearly – all five swept in the S-band packs do – the blend equals the live model to floating-point precision (`tests/test_demo.py` checks the synthetic pack against the optimizer's live model, and for both S-band packs that the blend of the two outermost cases reproduces every inner case's stored model). It falls back to the nearer case when the two models differ in structure, and to the nearest case with a stored model when one is missing. With several sliders off nominal the geometry follows the axis moved furthest, where the tracked notebook shows the combined position.
- **Packs beside the file or from the repository** instead of a bac-hardware checkout or `BAC_ANTENNA_PACKS`; under WebAssembly a URL is fetched with `pyodide.http.pyfetch` in an async cell, on CPython with `urllib`.

A Snapshot callout at the top names the visualizer version and the packs it was frozen with (`TOOL_VERSION`, `SNAPSHOT_DATE`, `DEMO_PACKS` in the constants cell); the file has no version of its own and is not updated when the notebook changes – a new snapshot replaces it. The two S-band pack zips are tracked under `demo/packs/` (1.8 MB each) so the mirrored notebook can fetch them; the release zip attached to the antenna stays the archival copy. `tests/test_demo.py` runs the demo headless on a synthetic pack, compares the blended geometry with the optimizer's live model, and on the pack zips in `demo/packs/`; the GitHub fetch itself is not exercised by the tests (no network in CI), only its failure path.

## 7. Files

```
bac_antenna_visualizer.py     the notebook
packs/                        local pack folders or zips (gitignored)
demo/bac_antenna_visualizer_demo.py   the frozen demo snapshot for molab (§6)
demo/packs/                   the two S-band pack zips the demo fetches from GitHub when none are beside it
tests/test_notebook.py        headless run on a pack the tool builds during the test, and on any pack found on the machine
tests/test_demo.py            the demo on the same synthetic pack, its geometry against the live model, and the pack zips in demo/packs/
tests/visualizer_testkit.py   builds the synthetic pack for both test modules
pyproject.toml                dependencies; the optimizer as a workspace dependency
tests/conftest.py             puts the notebook and the test helper on the path for the workspace pytest
```

## 8. Version History

The notebook's own revision history (its last cell) has the detail per version.

| Version | Date | Change |
| :-- | :-- | :-- |
| 0.3.9 | 2026-11-28 | Labels in Title Case – controls, stats, chart and axis titles, accordion names and download buttons; a unit or a file extension in parentheses stays as it is. American spelling in the copy. No figure moves. The pattern-frequency selector offers `center`. |
| 0.3.8 | 2026-10-27 | Design 1.0: the style cell and the chart constants are written by bac-design-tokens from the shared tokens – body text in Nunito Sans (IBM Plex Mono stays for code and chart figures), headings at 500, the BAC Ground console's surfaces (#F9F9F9 light, #1F1E1D dark) and muted gray, and the series palette is the tokens' shared chart set (blue, gray, ochre, green, red), which reads on a light and a dark surface alike, instead of the nebula tints. The fourth cut-plane color takes the palette's green, as before (index 4 is now red); the demo follows. No number changes. |
| 0.3.7 | 2026-10-24 | Chart text and axes defer to marimo's vega theme (right on a dark surface under the "system" setting too), one series palette on both surfaces, the dead `.vega-embed text` rule gone. No change to the numbers. Demo re-snapshotted from 0.3.7. |
| 0.3.6 | 2026-10-12 | Two bac.page links in the intro of the notebook and the demo: `bac.page/molab-antenna-viz-app` opens the demo in app mode, ready to use, `bac.page/molab-antenna-viz` as a notebook on molab (the old `molab-antenna-viz-demo` link is gone); both run the repository file. Sibling links point at the app links, the closing section carries both. Demo re-snapshotted from 0.3.6. |
| 0.3.5 | 2026-10-09 | The beamwidth glossary link fixed (`#beamwidth-hpbw`); FDTD linked on the method, S-parameters in Reflection and Coupling; the muted gray on the AA values of the shared tokens (#6C6B67 light, #A3A29C dark). Demo re-snapshotted from 0.3.5. |
| 0.3.4 | 2026-10-06 | Sibling links point at the molab short links; the demo was published at `bac.page/molab-antenna-viz-demo` (a link that went in 0.3.6; the demo's link is `bac.page/molab-antenna-viz-app`). |
| 0.3.3 | 2026-10-06 | Two clipped chart titles split into title and subtitle (`chart_title`); nothing else changes. Demo re-snapshotted from 0.3.3: it fetches its packs from `demo/packs/` on GitHub when none are beside it, which is what a molab mirror needs. |
| 0.3.2 | 2026-10-06 | Demo snapshot for molab added under `demo/` with tests (§6); README headings numbered. No change to the notebook. |
| 0.3.2 | 2026-10-02 | Moved from `tools/` to the `notebooks/` group with its four siblings; the paths it names follow. No change to what it shows. |
| 0.3.1 | 2026-10-02 | Brought onto the bac-utils conventions: SPDX header, ruff, tests collectable by the workspace pytest, a minimum version on the optimizer dependency. No change to what it shows. |
| 0.3.0 | 2026-09-28 | Runs locally only; molab code paths, the GitHub fallback and the wheel workflow removed; packs discovered from `BAC_ANTENNA_PACKS`, `packs/` and a bac-hardware checkout. |
| 0.2.0 | 2026-09-24 | Family conventions: the siblings' style and chart cells, two-column panel, headline cards, Smith chart, 3D pattern and field views in 0.2.x. |
| 0.1.0 | 2026-09-24 | First version: pack loader, one-axis interpolation, S-parameters, gain and axial ratio, pattern cuts. |

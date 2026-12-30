# bac-orbital-lifetime v0.2.11

Build a CubeSat – the order-of-magnitude lifetime of a CubeSat in a circular low Earth orbit, as a marimo notebook. The orbit decays under drag at −√(μa)·ρ·F/B until 120 km; the density is NRLMSIS 2.1 averaged along the orbit and embedded as a table, and the solar activity that drives it comes from the observed F10.7 and Ap record, the NOAA SWPC Cycle 25 prediction with its 75 % band, and a climatology of past cycles for whatever lies past the forecast. Ten scenarios run through the same spacecraft – NOAA nominal, low and high, six replays of past cycles, one constant-flux case – and the band they span is the answer; callouts judge it against the mission and the 5-year and 25-year disposal rules. Size, mass, deployables (which may deploy at end of mission, as a drag sail would) and an attitude switch at end of mission set the ballistic coefficient; a launch-date sweep shows where in the solar cycle a mission starts.

Use it at [bac.page/molab-orbital-lifetime-app](https://bac.page/molab-orbital-lifetime-app) (app mode, ready to use) or open it as a notebook at [bac.page/molab-orbital-lifetime](https://bac.page/molab-orbital-lifetime); both run this file from the repository. It is the fourth sibling of the [Link Budget](../bac-link-budget/), [Optical Payload](../bac-optical-payload/) and [Power Budget](../bac-power-budget/) notebooks and reads the orbit from their profiles.

## 1. Run

```sh
uvx marimo edit --sandbox notebooks/bac-orbital-lifetime/bac_orbital_lifetime.py
uv run --no-sync marimo edit notebooks/bac-orbital-lifetime/bac_orbital_lifetime.py
```

The file is about 175 kB because the density table and the solar snapshot are embedded as a few long data lines; the code itself is about 2'300 lines after the repository's formatter. It runs on [molab](https://molab.marimo.io) unchanged; the two bac.page links open this file from the repository's `main` branch – the app link on marimo.app in read mode with the code hidden, the notebook link in molab's editor – so a merged change is live at once and there is no copy to keep in step. With the NOAA switch on it fetches the current prediction (`urllib` on CPython, `pyodide.http` in the browser); otherwise it uses the embedded snapshot and says so.

## 2. Data Tables and Their Builders

`scripts/build_density_table.py` builds the orbit-averaged NRLMSIS 2.1 table (altitude × F10.7 × Ap × inclination) with `pymsis`; `scripts/build_solar_snapshot.py` assembles the observed record and the NOAA prediction, with `scripts/noaa_predicted_f107_2026-09-17.txt` as the snapshot it was built from. Both run as `uv run scripts/<name>.py` and print the string the notebook's data cell carries; the data cell is pasted from them, never edited by hand.

## 3. Numbers at the Defaults

BAC demo mission, 525 km SSO, 2.0 kg, four tape antennas, launch 2027-06, NOAA snapshot: 6.71 years in the NOAA nominal case, 5.64 years in the shortest and 8.78 years in the longest scenario, 511.8 km at end of mission, ballistic coefficient 38.5 kg/m², 0.0236 m² drag area before and after the attitude switch, 5.81 min/yr local-time drift at start; the 5-year rule is met in the nominal case with 4.71 years after the two-year mission and missed in the longest with 6.78, the 25-year rule is met throughout. These are the regression figures `tests/test_orbital_lifetime.py` holds. At 500 km (0.2.1 to 0.2.9) they were 5.90 / 4.90 / 7.14 years, 478.2 km and 4.89 min/yr. The two bounds of the reference orbit, nominal case from the altitude sweep: 2.4 years at 450 km, 16.2 years at 600 km, where the 5-year rule is missed by far.

## 4. Profiles

The panel starts from the BAC demo mission (1.5U, 2.0 kg placeholder, 525 km SSO, launch 2027-06 placeholder, four tape antennas). `examples/` holds the two shipped profiles: `bac-orbital-lifetime-profile-bac-demo-525km-sso.toml` and `bac-orbital-lifetime-profile-generic-3u-500km-sso.toml` (two deployed wings, Z face into the flow during the mission, tumbling after). The export carries `[results.orbital_lifetime]` with the lifetime band and every scenario. A sibling's profile loads its `[orbit]` only; a `[spacecraft]` table shared with the power budget is proposed for the Tooling Guide.

## 5. Tests

```sh
uv run --no-sync pytest notebooks/bac-orbital-lifetime
```

Sixteen checks through `notebooks/notebook_harness.py`: the regression figures above, plausible defaults, the drag-area geometry, the density table against `pymsis` recomputed along the orbit, the propagator against `scipy`'s integrator on the same rate function, monotonic sweeps, the decay-rate sign and scale, the profile round trip, the generic profile, a sibling's profile taking the orbit only, out-of-range and bad values clamped and reported, the analog scenarios bracketing the band, the small LTDN drift of an SSO, the launch-date sweep's shape, deployment at end of mission, and that `examples/` matches the shipped profile strings. `pymsis` and `scipy` are test dependencies only.

## 6. Open Items

From the 0.2.0 handoff: validate against flown CubeSats' TLE histories and against DAS; eccentric orbits, propulsion and re-entry date prediction are out of scope by decision; the BAC placeholders (antenna geometry, launch date, delivered inclination). Since 0.2.1 the style cell is the siblings' byte-identical one and the chart-conventions cell follows their shape (palette list, `style_chart(chart)`, `rule_x`/`rule_y`) plus this tool's scenario map.

## 7. Version History

The notebook's revision-history cell has the full text of every row.

| Version | Date | Change |
| :-- | :-- | :-- |
| 0.2.11 | 2026-12-30 | The status line for a power budget profile says that its body in `[spacecraft]` is read too, which that tool writes since its 0.6.0. No number changes. |
| 0.2.10 | 2026-12-27 | The BAC reference orbit is 525 km Sun-synchronous (was 500 km), one orbit for every BAC tool since 2026-12-16: the BAC profile, its name and the panel defaults move to 525 km and 97.5°, LTAN 10:30 (`ltdn_hours` 22.5, was 10.5; the lifetime does not depend on it). The example file is now `bac-orbital-lifetime-profile-bac-demo-525km-sso.toml`. Nominal lifetime 6.71 years (was 5.90). The five-year rule is still met in the nominal case, with 4.71 years after the mission, and missed in the longest with 6.78. The generic 3U stays at 500 km. |
| 0.2.9 | 2026-11-28 | Labels in Title Case – controls, stats, chart and axis titles, accordion names and download buttons; a unit or a file extension in parentheses stays as it is. American spelling in the copy. No figure moves. |
| 0.2.8 | 2026-10-27 | Design 1.0: the style cell and the chart constants are written by bac-design-tokens from the shared tokens – body text in Nunito Sans (IBM Plex Mono stays for code and chart figures), headings at 500, the BAC Ground console's surfaces (#F9F9F9 light, #1F1E1D dark) and muted gray, and the series palette is the tokens' shared chart set (blue, gray, ochre, green, red), which reads on a light and a dark surface alike, instead of the nebula tints. No number changes. |
| 0.2.7 | 2026-10-24 | Chart text and axes defer to marimo's vega theme (right on a dark surface under the "system" setting too), one series palette on both surfaces, the dead `.vega-embed text` rule gone. No change to the numbers. |
| 0.2.6 | 2026-10-12 | Two bac.page links in the intro: `bac.page/molab-orbital-lifetime-app` opens the notebook in app mode, ready to use, `bac.page/molab-orbital-lifetime` as a notebook on molab; both run the repository file. Sibling links point at the app links, the closing section carries both. Numbers unchanged. |
| 0.2.5 | 2026-10-09 | The LTDN glossary link fixed (`#ltdn` does not exist); first-use links added for the drag, solar and disposal terms; closing line linked as in the siblings; the muted gray on the AA values of the shared tokens (#6C6B67 light, #A3A29C dark); numbers unchanged. |
| 0.2.4 | 2026-10-06 | bac.page links point at the molab short links. |
| 0.2.3 | 2026-10-06 | The "Solar Activity Assumed" chart was empty in the browser (a dot in the data column name, which Vega-Lite reads as nested access); fixed, numbers unchanged. |
| 0.2.2 | 2026-10-06 | Every chart title split into a short title and a subtitle with the reading note; the decay title no longer repeats the legend; numbers unchanged. |
| 0.2.1 | 2026-10-06 | The BAC planning orbit moves to 500 km (was 450 km) with the 97.4° inclination; the siblings' style cell and chart-conventions shape replace the reconstructed ones (nebula series colors); the regression figures re-recorded. First edit made in the repository. |
| 0.2.0 | 2026-09-18 | Lifetime against launch date sweep (quarterly over eight years, three NOAA scenarios); deployables can deploy at end of mission; scenario sources in the CSV. Into bac-utils on 2026-10-02 as a byte-identical copy with its scripts and tests. |
| 0.1.0 | 2026-09-17 | First version: NRLMSIS 2.1 table, NOAA prediction with band, six analog cycles, constant case, deployables, attitude switch, local time drift, sensitivity sweeps, profile contract with `[results.orbital_lifetime]`. |

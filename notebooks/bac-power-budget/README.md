# bac-power-budget v0.6.0

Build a CubeSat – a first-order energy balance on one timeline, as a marimo notebook. The optical payload's propagator (two-body plus J2, RAAN from the LTDN, Almanac Sun, 10 s steps) is extended with the link budget's station test and a per-face illumination model, so one run gives, per sample, sunlit or in shadow, over the station, over the target and whether the target is lit. Generation comes from the solar panels in an editable table, each with a face and an area, under tumbling, nadir-pointed or Sun-pointed attitude, consumption from an editable table of average watts per mode, the beacon from cadence arithmetic, and the two integrate into a battery state of charge with a safe-mode fallback. Payload activations come from one of nine trigger modes with gates and caps. Six cards answer what duty cycle the radio and the camera can have before the battery goes negative.

Use it at [bac.page/molab-power-budget-app](https://bac.page/molab-power-budget-app) (app mode, ready to use) or open it as a notebook at [bac.page/molab-power-budget](https://bac.page/molab-power-budget); both run this file from the repository. Its siblings are the [Link Budget](../bac-link-budget/) and [Optical Payload](../bac-optical-payload/) notebooks, with which it exchanges mission profiles.

## 1. Run

```sh
uvx marimo edit --sandbox notebooks/bac-power-budget/bac_power_budget.py
uv run --no-sync marimo edit notebooks/bac-power-budget/bac_power_budget.py
```

The file runs on [molab](https://molab.marimo.io) unchanged. The two bac.page links open this file from the repository's `main` branch – the app link on marimo.app in read mode with the code hidden, the notebook link in molab's editor – so a merged change is live at once and there is no copy to keep in step.

## 2. Profiles

The panel starts from the BAC demo mission (1.5U, LG MJ1 2S2P, Anysolar SM141K10TF modules on the four side faces, the placeholder loads). `examples/` holds the two shipped profiles: `bac-power-budget-profile-bac-demo-1u5.toml` and `bac-power-budget-profile-generic-1u.toml`. The body travels in the shared `[spacecraft]` table (`form_factor`, `size_x_cm`, `size_y_cm`, `size_z_cm`), the solar panels as `[[panels]]` tables (`name`, `face`, `area_cm2`, `deployed`), the pointing in letter form in `[generation] attitude` (`tumbling`, `nadir_zm`, `sun_xp` to `sun_zm`) and the loads as `[[loads]]` tables; the export adds `[results.power_budget]` for the siblings. A link budget profile loads with its station, downlink share and the LoRa SF12 packet airtime for the backstop beacon, and its pass statistics feed a cross-check callout; an optical payload profile with its target, half its swath as the reach, its frames per day and its Sun-elevation gate, its 30-day span clamped to the 7-day slider. An orbital lifetime profile loads with its orbit and body, and one panel per side face to match. A panel with the name of a `[[deployables]]` entry is the same object: it takes the area and the deployed state it does not give itself, and a disagreement is reported. Profiles from before 0.6.0 (`cubesat`, `faces_x`, `modules_per_z_face`) still load, with the same figures.

## 3. Numbers at the Defaults

525 km SSO, LTAN 10:30 (LTDN 22:30), epoch 2027-06-21, two days, tumbling, 50 °C cells, 2S2P modules as shipped: 51.1 Wh/day generated at the battery against 89.0 Wh/day asked by the nominal schedule; requested margin −1.58 W, run margin −0.32 W after 22.3 h of safe mode; worst state of charge 39 %; eclipse fraction 36 %; CW beacon 5.76 Wh/day; pack 50.9 Wh with 15.3 Wh usable at 30 % depth of discharge; module MPP 10.0 V hot against the 11.7 V the LTM8062 needs, so the charger-headroom callout fires; 3.0 passes per day over Bern (in these two days; the link budget's average is 3.73); sustainable pass minutes and frames 0 because the nominal watts alone exceed generation. These are the regression figures `tests/test_power_budget.py` holds; every load in the BAC profile is a labeled placeholder.

## 4. Tests

```sh
uv run --no-sync pytest notebooks/bac-power-budget
```

Through `notebooks/notebook_harness.py` as the siblings: the energy balance, pack and charger figures, single-phase pass statistics, the order of the mode totals, the export contract and its round trip, the panel table (module count, faces, deployed panels, matching with deployables), profiles from before 0.6.0, the generic profile, invalid loads reported, and that `examples/` matches the shipped profile strings. `notebooks/tests/test_cross.py` checks the exchange with the siblings.

## 5. Version History

The notebook's revision-history cell has the full text of every row.

| Version | Date | Change |
| :-- | :-- | :-- |
| 0.6.0 | 2026-12-30 | The body comes from the shared `[spacecraft]` table and the solar panels are a table of their own, `[[panels]]` with `name`, `face`, `area_cm2` and `deployed`, one row per panel in the control panel too; a panel holds as many whole modules as its area allows. Attitudes are written in letter form: `tumbling`, `nadir_zm`, and `sun_xp` to `sun_zm`, so Sun-pointed names its face. The form factors 6U, 12U and Custom join. An orbital lifetime profile loads with its orbit and body; a panel named like one of its deployables takes the missing area and state from it, and a disagreement is reported. Profiles from before 0.6.0 load as they did, with the same figures. The generic profile's radio draws (3.0 and 0.2 W) sat in the wrong table and were ignored; they count now, so its pass draw falls from 4.88 to 2.44 W. No figure of the BAC profile moves. |
| 0.5.9 | 2026-12-27 | The BAC reference orbit is 525 km Sun-synchronous (was 500 km), one orbit for every BAC tool since 2026-12-16: the BAC profile and the panel default move to 525 km and 97.5°. The node is LTAN 10:30, as in the bac-software simulation, so `ltdn_hours` goes from 10.5 to 22.5: a plane 180° away, with the daylit pass on the ascending side. The export's orbit line names both local times. The reach over the location follows the optical payload's half swath at 525 km, 103 km; it still had the 88 km of 450 km. The altitude slider steps by 5 km. The generic profile stays at 500 km and LTDN 10:30. The regression figures are re-recorded. |
| 0.5.8 | 2026-11-28 | Labels in Title Case – controls, stats, chart and axis titles, accordion names and download buttons; a unit or a file extension in parentheses stays as it is. American spelling in the copy. No figure moves. |
| 0.5.7 | 2026-10-27 | Design 1.0: the style cell and the chart constants are written by bac-design-tokens from the shared tokens – body text in Nunito Sans (IBM Plex Mono stays for code and chart figures), headings at 500, the BAC Ground console's surfaces (#F9F9F9 light, #1F1E1D dark) and muted gray, and the series palette is the tokens' shared chart set (blue, gray, ochre, green, red), which reads on a light and a dark surface alike, instead of the nebula tints. The imaging bands take the palette's green, as before (index 4 is now red). No number changes. |
| 0.5.6 | 2026-10-24 | Chart text and axes defer to marimo's vega theme (right on a dark surface under the "system" setting too), one series palette on both surfaces, the dead `.vega-embed text` rule gone. No change to the numbers. |
| 0.5.5 | 2026-10-12 | Two bac.page links in the intro: `bac.page/molab-power-budget-app` opens the notebook in app mode, ready to use, `bac.page/molab-power-budget` as a notebook on molab; both run the repository file. Sibling links point at the app links, the closing section carries both. Numbers unchanged. |
| 0.5.4 | 2026-10-09 | Power rails link to a power-rail glossary entry instead of the deployer-rail one; first-use links added (solar strings, tumbling, nadir, degraded mode, time on air, orbit-average power, load shedding, eFuses); the muted gray on the AA values of the shared tokens (#6C6B67 light, #A3A29C dark); numbers unchanged. |
| 0.5.3 | 2026-10-06 | bac.page links point at the molab short links. |
| 0.5.2 | 2026-10-06 | The shared `chart_title` helper added to the chart-conventions cell; numbers unchanged. |
| 0.5.1 | 2026-10-06 | The BAC planning orbit moves to 500 km (was 450 km) in the BAC profile and the panel default; the regression figures re-recorded. First edit made in the repository. |
| 0.5.0 | 2026-09-14 | Homogenization with the siblings: intro, warning, title-case headings, assumptions with glossary links, report header and export text; two cross-checks from the siblings' results tables; profile author detection by signature table; the LoRa backstop's airtime from a link budget 0.7.0 profile; the beacon ladder documented in the BAC profile. Into bac-utils on 2026-10-02 as a byte-identical copy. |
| 0.4.1 | 2026-09-14 | Tighter wording; Schedule at the top; charts fill the width; passes and activations as bands. |
| 0.4.0 | 2026-09-14 | Panel wording, S and P module controls, modules to 4U, three rows of two cards, radio row; GUI-review fixes to the activation mechanics and face packing. |
| 0.3.0 | 2026-09-14 | Nine payload trigger modes with gates and caps; configurable modules with a fit check; review fixes (rated irradiance per cell, radio controls set the radio row, mode columns are the draw in that mode, validated loads, requested against run margin). |
| 0.2.0 | 2026-09-13 | Imaging generalized to payload; more cells; volts beside the SoC sliders; beacon policy; scenarios explained. |
| 0.1.0 | 2026-09-13 | Initial version: one timeline, per-face generation, loads per mode, beacon, state of charge with safe mode. |

# bac-optical-payload v0.7.9

Build a CubeSat – a first-order model of what a camera on a small satellite produces, as a marimo notebook with two modes. **Earth observation**: sensor, lens and orbit in; ground sample distance, swath and field of view, Rayleigh spot and sampling factor Q, motion and attitude smear, rolling-shutter skew, the footprint envelope and geolocation uncertainty, frame sizes raw, compressed and as a thumbnail, days to downlink, and access and illumination over a target with the access edges solved between samples. **Boom**: the same camera on a deployable boom looking back at the spacecraft – fill fraction, corners in frame, side view, a sweep of fill against boom length, and a depth-of-field check. A camera dropdown sets sensor and lens from a product (Raspberry Pi cameras, CHC5 modules, action cameras, DJI O4 air units, a phone).

Use it at [bac.page/molab-optical-pld-app](https://bac.page/molab-optical-pld-app) (app mode, ready to use) or open it as a notebook at [bac.page/molab-optical-pld](https://bac.page/molab-optical-pld); both run this file from the repository. Its siblings are the [Link Budget](../bac-link-budget/) and [Power Budget](../bac-power-budget/) notebooks, with which it exchanges mission profiles.

## 1. Run

```sh
uvx marimo edit --sandbox notebooks/bac-optical-payload/bac_optical_payload.py
uv run --no-sync marimo edit notebooks/bac-optical-payload/bac_optical_payload.py
```

The file runs on [molab](https://molab.marimo.io) unchanged. The two bac.page links open this file from the repository's `main` branch – the app link on marimo.app in read mode with the code hidden, the notebook link in molab's editor – so a merged change is live at once and there is no copy to keep in step. The map's tiles and coastline need the browser online.

## 2. Profiles

The panel starts from the BAC primary imager (IMX477, C-mount 16 mm f/1.4, 525 km, Bern). `examples/` holds the three shipped profiles: `bac-optical-payload-profile-bac-demo-primary-imager.toml`, `bac-optical-payload-profile-bac-demo-boom-camera.toml` and `bac-optical-payload-profile-generic-1u-camera-module-3.toml`. The export carries `[map]` and `[results.optical_payload]` (frames, sizes, reach) for the siblings. A link budget profile loads with its station as the target and its usable kB/day as the downlink volume; a power budget profile with its activation location, planned activations and Sun-elevation gate.

## 3. Numbers at the Defaults

50.9 m GSD at nadir, 206.3 × 154.6 km swath, 22.23° × 16.75° field, 30.8 m Rayleigh spot, Q 0.50, 0.07 px motion smear, 2.8 px skew, 18'495 kB raw and 1'850 kB compressed per frame, 94.99 min period, 103.1 km reach at nadir and 57.2 km net of the pointing error, five accesses over Bern in 30 days of 15.0, 14.5, 11.1, 9.8 and 2.7 s, three of them lit. Boom profile: 38.4 % fill, 8 of 8 corners, 598 mm to the center, hyperfocal 11'437 mm, depth of field 569–631 mm. Generic 1U: 147.7 m GSD, 0.53 accesses per day. These are the regression figures `tests/test_optical_payload.py` holds. Against 500 km (0.7.1 to 0.7.8): 5 % coarser GSD, 5 % wider swath and 5 % more reach. The access list belongs to one 30-day span and one node, so its change from four to five is not a trend.

## 4. Tests

```sh
uv run --no-sync pytest notebooks/bac-optical-payload
```

Through `notebooks/notebook_harness.py` as the siblings: the Earth geometry, data volume, reach and solved accesses, the spherical ground-offset helper, the boom and generic profiles, the focus refusal, the export contract and that `examples/` matches the shipped profile strings. `notebooks/tests/test_cross.py` checks the exchange with the siblings, including the 5.91 days to downlink a raw frame on the link budget's 3'127 kB/day.

## 5. Version History

The notebook's revision-history cell has the full text of every row.

| Version | Date | Change |
| :-- | :-- | :-- |
| 0.7.9 | 2026-12-27 | The BAC reference orbit is 525 km Sun-synchronous (was 500 km), one orbit for every BAC tool since 2026-12-16: the two BAC profiles and the panel default move to 525 km and 97.5°. The node is LTAN 10:30, as in the bac-software simulation, so `ltdn_hours` goes from 10.5 to 22.5: a plane 180° away, with the daylit pass on the ascending side. The export's orbit line names both local times. The primary-imager profile takes the link budget 0.7.9 volumes; the altitude slider steps by 5 km. The generic profile stays at 500 km and now carries its inclination and node itself instead of taking the panel's. The regression figures are re-recorded. |
| 0.7.8 | 2026-11-28 | Labels in Title Case – controls, stats, chart and axis titles, accordion names and download buttons; a unit or a file extension in parentheses stays as it is. American spelling in the copy. No figure moves. |
| 0.7.7 | 2026-10-27 | Design 1.0: the style cell and the chart constants are written by bac-design-tokens from the shared tokens – body text in Nunito Sans (IBM Plex Mono stays for code and chart figures), headings at 500, the BAC Ground console's surfaces (#F9F9F9 light, #1F1E1D dark) and muted gray, and the series palette is the tokens' shared chart set (blue, gray, ochre, green, red), which reads on a light and a dark surface alike, instead of the nebula tints. The fifth series of the focus chart takes the palette's green, as before (index 4 is now red). No number changes. |
| 0.7.6 | 2026-10-24 | Chart text and axes defer to marimo's vega theme (right on a dark surface under the "system" setting too), one series palette on both surfaces, the dead `.vega-embed text` rule gone. No change to the numbers. |
| 0.7.5 | 2026-10-12 | Two bac.page links in the intro: `bac.page/molab-optical-pld-app` opens the notebook in app mode, ready to use, `bac.page/molab-optical-pld` as a notebook on molab; both run the repository file. Sibling links point at the app links, the closing section carries both. This tool's short link is `molab-optical-pld` (was `molab-optical-payload`); the export footer follows. Numbers unchanged. |
| 0.7.4 | 2026-10-09 | Glossary links added on first use (pixel pitch, image circle, geolocation accuracy, access, depth of field); the Q thresholds named as Holst's resolution reading, with Q = 2 for Nyquist sampling beside them; the muted gray on the AA values of the shared tokens (#6C6B67 light, #A3A29C dark); numbers unchanged. |
| 0.7.3 | 2026-10-06 | bac.page links point at the molab short links. |
| 0.7.2 | 2026-10-06 | Chart titles that Altair clipped split into a short title and a subtitle (`chart_title`); numbers unchanged. |
| 0.7.1 | 2026-10-06 | The BAC planning orbit moves to 500 km (was 450 km) in the two BAC profiles and the panel default; the primary-imager profile takes the link budget 0.7.1 volumes; the regression figures re-recorded. First edit made in the repository. |
| 0.7.0 | 2026-09-14 | Review fixes (accesses solved between samples, saved sensor and lens win over the preset, capacity import says when it has nothing, impossible focus refused, one spherical ground geometry, IMX296 color with a mono row); DJI O4 presets; power budget profiles load; `[map]` shared with the link budget; `reach_km` in the results; homogenized intro, warning, headings and assumptions. Into bac-utils on 2026-10-02 as a byte-identical copy. |
| 0.6.0 | 2026-09-13 | Camera dropdown with product presets; TT240-40 lens; `tool` and `[results.optical_payload]` in the profile; link budget profiles load. |
| 0.5.3 | 2026-09-13 | RunCam 5 and iPhone 18 Pro as scale references; lens circle fixes; 6 mm CS-mount lens. |
| 0.5.2 | 2026-09-11 | Depth of field in the boom views behind a switch. |
| 0.5.1 | 2026-09-11 | Downlink defaults revisited; BAC profiles carry the link budget's volumes. |
| 0.5.0 | 2026-09-11 | Earth observation mode named; thirteen target presets with a custom option; map at full width. |
| 0.4.0 | 2026-09-11 | Grayscale CARTO tiles following the theme; every map layer clipped. |
| 0.3.0 | 2026-09-11 | Map at the top of the results with tiles under the coastline. |
| 0.2.0 | 2026-09-11 | Common and mode columns in the panel; boom sweep, face labels, side view. |
| 0.1.0 | 2026-09-10 | Initial version: Earth observation geometry, smear, skew, pointing, access, data volume; boom mode. |

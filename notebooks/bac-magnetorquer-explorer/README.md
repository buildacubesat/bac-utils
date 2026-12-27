# bac-magnetorquer-explorer v0.1.0

Build a CubeSat – PCB magnetorquer coils on a side panel, as a marimo notebook over [bac-magnetorquer-coil](../../tools/bac-magnetorquer-coil/). Set the track, the layers, the margins, the terminals and the drive; the layout is rebuilt around the mounting holes, and the turns, resistance, dipole moment and power follow, with a drawing and a sweep of one setting.

It runs locally only: the layout comes from the tool's package, which is not on PyPI, so there is no bac.page link and no molab copy. How the layout is built and what the figures mean is in the tool's README, sections 4 to 6.

## 1. Run

```sh
uv run --no-sync marimo run notebooks/bac-magnetorquer-explorer/bac_magnetorquer_explorer.py     # as an app
uv run --no-sync marimo edit notebooks/bac-magnetorquer-explorer/bac_magnetorquer_explorer.py    # as a notebook
```

## 2. Settings File

"Load Settings (.toml)" takes the file the command line reads with `--config`, and "Download Settings (.toml)" writes one, with `name`, `tool` and `tool_version` on top. Settings that have no control, such as keepouts, vias and the temperature range, are kept from the loaded file. A value outside a control's range is clamped, and the line under the button names it. Tables the tool does not know are ignored and named. A relative `board.file` is looked up from the folder marimo was started in.

## 3. Numbers at the Defaults

XY 2U side panel v1r2, 4 layers of 35 µm copper, 0.20 mm track, 0.15 mm spacing, 5 V: 22 turns per layer, 123.4 Ω, 40.5 mA, 203 mW, 0.0501 A·m² at 20 °C and 0.0399 A·m² at 85 °C, which is 40 % of the 0.1 A·m² placeholder target. `tests/test_magnetorquer_explorer.py` holds these figures.

## 4. Tests

```sh
uv run --no-sync pytest notebooks/bac-magnetorquer-explorer
```

The default figures, the sweep through the present setting, a loaded file with clamped, kept and ignored values, the saved file read back by the tool, the report, and a bad file that leaves the defaults in place.

## 5. Version History

| Version | Date | Changes |
| :-- | :-- | :-- |
| 0.1.0 | 2026-12-27 | First version of its own, on `bac-magnetorquer-coil` 0.3.0. It was `notebook.py` in that tool's folder in 0.1.0 and 0.2.0. New: the family's panel, sidebar and headline cards, the sweep chart, loading and saving the settings file, a report, and callouts for the target and the layout. |

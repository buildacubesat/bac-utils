# bac-magnetorquer-coil v0.3.0

Build a CubeSat – explore PCB magnetorquer coil layouts on a panel outline. Set track width, spacing, layer count, margins and terminal positions, and get the turns that fit, resistance, current, dipole moment and power – plus a drawing, parameter sweeps and a KiCad preview board. The notebook [bac-magnetorquer-explorer](../../notebooks/bac-magnetorquer-explorer/) puts the same settings on sliders.

The default board is the XY 2U side panel: outline, aperture and M3 holes of `adcs/magnetorquer-placeholder-XY/2U` v1r2 in bac-hardware. Any other board works by pointing at its `.kicad_pcb`. The two ends of the coil are `MTQ_A` and `MTQ_B`; by default each lands on a tab on a long inside edge of the aperture.

## 1. Install

```sh
uv tool install ./tools/bac-magnetorquer-coil     # from the bac-utils checkout
bac-magnetorquer-coil report
```

The tool works without a config: the built-in defaults describe the XY 2U panel at 5 V. `bac-magnetorquer-coil --config xy-2u.toml --init` writes the commented example for editing; without `--config` it goes to `~/.config/bac/bac-magnetorquer-coil.toml`, which is then read on every run.

## 2. Usage

```
bac-magnetorquer-coil [--config PATH] report [--set KEY=VALUE]... [--json]
bac-magnetorquer-coil [--config PATH] render [--set KEY=VALUE]... [-o FILE] [--dpi N] [--dry-run]
bac-magnetorquer-coil [--config PATH] sweep --vary KEY=A:B:STEP|V1,V2 [--vary ...] [--set ...] [-o CSV] [--plot FILE] [--metric NAME] [--dry-run]
bac-magnetorquer-coil [--config PATH] kicad [--set KEY=VALUE]... [-o FILE] [--dry-run]
bac-magnetorquer-coil import-board BOARD -o JSON [--name NAME] [--dry-run]
bac-magnetorquer-coil boards | -l
bac-magnetorquer-coil [--config PATH] --init [--dry-run]
```

`--config` sits before the subcommand, as in the sibling tools. `--set` overrides one setting for one run and can be repeated: `--set coil.track_width=0.4 --set tabs.a.along=25`. `--dry-run` computes the layout and names the files a run would write or replace; an existing output file is replaced without a question.

| Command | What It Does |
| :-- | :-- |
| `report` | Turns, resistance, current, dipole moment, share of the target, power, clearances found. |
| `render` | Drawing of the whole board with close-ups of the `MTQ_A` terminal and a mounting hole (PNG, SVG, PDF). |
| `sweep` | Table over one or two varied settings; `-o` for all figures as CSV, `--plot` for a line plot of `--metric`. |
| `kicad` | Stand-alone preview board with tracks, arcs and vias on one net. |
| `import-board` | Read Edge.Cuts and mounting holes from a `.kicad_pcb` into a board `.json` for `board.file`. |
| `boards` | List the built-in board outlines, one per line, as `-l` does. |

```sh
bac-magnetorquer-coil sweep --vary coil.track_width=0.2:0.6:0.1 --vary coil.layers=2,4,6 \
    -o sweep.csv --plot sweep.png --metric dipole_per_sqrt_watt
```

## 3. Settings

Lengths are in millimeters from the board center, seen from the outside face, long axis up. On the XY panels the upper short edge is the Zp side. A board whose long axis lies along x in KiCad is turned by 90° on import. The example config lists every setting with a comment; the main ones:

| Setting | Meaning |
| :-- | :-- |
| `coil.track_width`, `coil.track_spacing` | Copper width and gap. |
| `coil.layers` | Copper layers, wound in series. Even counts bring both coil ends to the same edge of the winding. |
| `coil.copper_outer_um`, `coil.copper_inner_um` | Copper thickness. |
| `coil.margin_outer`, `coil.margin_inner` | Copper to board edge and to aperture edge. The vias sit in these margins. |
| `coil.hole_clearance` | Copper to a mounting hole pad. |
| `coil.pack` | `outer` packs the turns against the board edge (largest area), `inner` against the aperture. |
| `coil.max_turns` | Turns per layer, 0 for as many as fit. |
| `coil.corner_radius`, `coil.jog_length` | Smallest centerline radius; length over which a turn steps to the next. |
| `[[tabs]]` | Tabs on the long inside edges: `edge` (`xm` or `xp`, the left or the right one; `x-` and `x+` are read too), `along`, `width`, `depth`, pad position. |
| `[mtq_a]`, `[mtq_b]` | Which tab each coil end lands on. `mtq_b.tab = ""` ends the winding after full turns, next to `MTQ_A`. |
| `[[keepouts]]` | Circles or rectangles the coil routes around, for example relief holes. |
| `[drive]` | Voltage (5 V), driver resistance, current limit, duty, `target_dipole`. |
| `[environment]` | Temperatures for the resistance range, reference field, emissivity. |

`drive.target_dipole` defaults to 0.1 A·m². It is a placeholder until the ADCS sets a requirement: about 2.6 times the 0.038 A·m² of a flown 1U solar panel coil (GomSpace NanoPower P110) on a panel of twice the area, and half the roughly 0.2 A·m² of off-the-shelf torque rods. The report gives the share of the target reached at `environment.temp_max_c`, where the resistance is highest and a voltage-driven coil is weakest.

## 4. How the Layout Is Built

- Turns are offset curves of the board edge, or of the aperture. A mounting hole or keepout is passed on the free side until a turn would touch it; from there on the turns bend around it. The turn count is set by the narrowest section – on the XY 2U panel at the M3 holes.
- Every layer uses each turn from its seam to one jog length before the seam, then steps to the next turn. Odd layers wind outward, even layers back inward, in the same sense.
- The seam moves back by one jog length per layer, so a layer ends where the next one starts. The via sits there, pushed into the margin.
- Each jog starts slightly earlier than the one inside it, so the slanted pieces keep the full spacing.
- All clearances carry a 2 µm guard, so the exported tracks stay at or above the set spacing.

## 5. What the Figures Mean

- **Resistance**: copper at 1.724e-8 Ω·m (20 °C), 0.393 %/K, nominal width and thickness. Etch tolerance and vias are not included.
- **Enclosed area**: integrated along the whole conductor, leads included, closed by a straight line between the two pads.
- **Dipole moment**: current × enclosed area. Current is voltage / (coil + driver resistance), capped by `drive.current_limit`.
- **Layers and turns**: at a fixed voltage the dipole moment depends on track width and copper thickness, not on the number of turns or layers. More turns or layers lower the power for the same moment – compare layouts by `dipole_per_sqrt_watt`.
- **Power at target**: the average power when the drive is pulsed down to the target, shown when the target is within reach.
- **Inductance**: one rectangular loop with the mean turn size and the mean geometric distance of the winding cross-section, times turns squared. An estimate, not checked against a field solver or a measurement.
- **Temperature rise**: radiation only from the board area, no conduction into the structure. A rough upper bound for a board in vacuum.

## 6. Limits

- Layers are wound in series only.
- An odd layer count leaves `MTQ_B` on the far edge of the winding; the tool warns and draws no lead for it.
- The KiCad file is a preview for viewing, measuring and DRC. Tracks are on a single net and the terminal pads are drawn on `Cmts.User`. It has not been opened in KiCad yet.
- The figures come from a model. Nothing here has been measured on a board.

## 7. Output and Exit Codes

`report --json` prints the config, the result and the clearances as one JSON object on stdout and nothing else; the warnings are in `result.warnings`. `boards` and `-l` print plain names. Every other run opens with the tool and what it does and closes with a summary. Exit codes: 0 done, 1 no turn fits or a file could not be read or written, 2 bad arguments or settings.

## 8. Tests

```sh
uv run --no-sync pytest tools/bac-magnetorquer-coil
```

The geometry tests check the clearances found in the finished layout, that every layer is one conductor that never comes closer to itself than the spacing, that the vias clear the other layers, and the figures against a hand calculation.

## 9. Version History

| Version | Date | Changes |
| :-- | :-- | :-- |
| 0.3.0 | 2026-12-27 | Reviewed against the Project & Tooling Guide 0.28. Every run opens and closes as in the sibling tools; `--dry-run` on everything that writes a file; `-l`; a replaced file is named as such; `render` and `kicad` exit 1 when no turn fits, as `report` does. Tab edges are `xm` and `xp`, with `x-` and `x+` still read. Labels in Title Case, tables from `bac-common`, the sweep table fits 80 columns, plots carry names and units in place of keys, drawings use the shared chart colors. Settings files may carry `name`, `tool`, `tool_version` and `[results]`. The notebook moved to `notebooks/bac-magnetorquer-explorer`; the `notebook` extra is gone. No figure changes. |
| 0.2.0 | 2026-12-08 | Coil ends named `MTQ_A` and `MTQ_B` (`[mtq_a]`, `[mtq_b]`); 5 V default; `drive.target_dipole` with the share reached at the hot end; command line on `bac-common` with `--config` before the subcommand and `--init`; American spelling. |
| 0.1.0 | 2026-12-08 | First version: turns around mounting holes and keepouts, one spiral per layer with vias, tabs and terminals, electrical and magnetic figures, drawing, sweeps, KiCad preview, notebook. |

# bac-kicad-generate-artifacts v0.12.0

Build a CubeSat – the release bundle of a KiCad project from one command. For every project folder given, the tool drives `kicad-cli` through the stages of a hardware release and puts the results into one folder: a 720 × 720 px 3D render with a scale gizmo, a 1920 × 1080 px pinout plot, the schematic PDF, the CSV BOM – with the part catalogs configured also a dev and a flight build BOM, a JLCPCB assembly file and an issues list –, an optional interactive HTML BOM, an optional frozen project with one build's parts written in, Gerbers and Excellon drills, the pick-and-place centroid file, the STEP model with author and organization in its header, an optional QR code on the board, a timestamped manufacturing ZIP, an optional KiKit panel of the board with a fabrication set of its own, and an optional draft of the release summary. Every file is named after the BAC artifact scheme `<prefix>-<subsystem>-<name>-<vXrY>-<kind>.<ext>`, with the version and revision read from the board's title block.

Everything specific to a project – output root, naming prefix, author, render engine and mask color, BOM scheme and fields, part catalogs, plugin paths – lives in `~/.config/bac/bac-kicad-generate-artifacts.toml`, written by `--init`. The defaults are BAC's; §10 says what to change for another project.

## 1. Install

```sh
uv tool install ./tools/bac-kicad-generate-artifacts   # from the bac-utils checkout
bac-kicad-generate-artifacts --init
```

Programs on `PATH` at run time: `kicad-cli` from KiCad 10 (the stages are written against the 10.x command set and tested with 10.0.3; the tool does not probe the help text for older builds) and `inkscape` or `rsvg-convert` (librsvg) to rasterize the pinout plot. The WebP images are encoded by Pillow, so `cwebp` is no longer needed. Optional: a system `python3` that imports `pcbnew`, with the InteractiveHtmlBom plugin, for `--ibom`; [KiKit](https://github.com/yaqwsx/KiKit) 1.8 or newer for `--panel`, installed for the Python that imports `pcbnew`; `xdg-open`/`open` and `gerbview` for `--open`. The tool depends on `bac-common` and `bac-cad-preview` (the renderer, which brings numpy, trimesh, networkx and lxml) from this repository, so it installs from the checkout, not from PyPI.

## 2. Usage

```
bac-kicad-generate-artifacts [options] KICAD_DIR [KICAD_DIR ...]
```

```sh
bac-kicad-generate-artifacts ~/bac/bac-hardware/inhibit/deployment-switch/kicad10
bac-kicad-generate-artifacts --ibom --qr https://bac.page/dsw-v1 --open deployment-switch/kicad10
bac-kicad-generate-artifacts --dry-run --skip step panel-a/kicad10 panel-b/kicad10
bac-kicad-generate-artifacts --freeze flight --only freeze ~/bac/bac-hardware/eps/main-board/kicad10
bac-kicad-generate-artifacts --panel auto --release-summary ~/bac/bac-hardware/eps/battery-contact/kicad10
bac-kicad-generate-artifacts --bom-scheme legacy ~/nihil.space/blackwing-cm5-payload-v1/design/kicad10
```

`KICAD_DIR` is the folder that holds the `.kicad_pro`, `.kicad_pcb` and `.kicad_sch` files. Several folders are processed in turn; one failing folder does not stop the others, and the summary (projects, done, failed) is printed on every path. Exit codes: `0` every project done, `1` at least one stage or project failed, or the config file is invalid, `2` bad arguments.

| Option | Effect |
| :-- | :-- |
| `--out-dir DIR` | Output root: each project gets `DIR/<base>/`. Default: `root` in the config, else each board's own `releases/<vXrY>/artifacts/`, with no `<base>/` folder below it (§4). `--desktop DIR`, the name before 0.11.0, still works. |
| `--only STAGES`, `--skip STAGES` | Run only, or run without, the named stages (comma-separated; §3 has the names). An unknown name exits 2 and lists them. |
| `--ibom` | Also build the interactive HTML BOM (opt-in: it needs KiCad's own Python). |
| `--qr TEXT` | Replace the `QR_MARKER` text boxes on the board with a QR code of `TEXT` (§6). |
| `--render ENGINE` | `bac` (the default, and `engine` in `[render]`): the BAC renderer with the scale gizmo. `kicad`: kicad-cli's own raytraced render, as before 0.9.0 (§3.1). |
| `--mask-color COLOR` | Solder mask of the `bac` render: `default` (the BAC green on every board), `board` (the color in the board's stackup) or a color – `green`, `red`, `blue`, `purple`, `black`, `white`, `yellow` or `#RRGGBB` (§3.1). |
| `--bom-scheme SCHEME` | `thin` (the default, and `scheme` in `[bom]`): the schematic carries value, footprint and manufacturer part number and the catalogs supply the rest (§5). `legacy`: the symbols carry manufacturer, package, tolerance and the rating fields themselves – the plain export gets those columns and no catalog is read (§5.3). |
| `--freeze BUILD` | Also write the frozen project of the `dev` or `flight` build next to the project folder (§5.2). |
| `--panel PRESET` | Also panelize the board with KiKit and make the panel's fabrication set (§3.2). `PRESET` is a KiKit preset file, or `auto` for the one kept beside the board. |
| `--release-summary` | Also draft the release summary `releases/<vXrY>.md`; one that exists is left as it is (§3.4). |
| `--tag vXrY` | The revision tag of this run, in place of the board's title block (§4). Not together with `--patch`. |
| `--patch N` | Patch revision on the tag: `v1r2` becomes `v1r2.N`. |
| `--open` | Open the output folder in the file manager and the ZIP in GerbView when the project is done. |
| `--dry-run` | Print the plan and record the commands (`--debug` shows them); nothing is written, not even the output folder. The QR stage only names its text, so the recorded board paths are the project's own. |
| `--config PATH`, `--init` | Another config file; first-time setup (§4). |

The run prints an opening panel, a rule per project with the board, title, revision, schematic and output folder, one `✓` line per stage with the file it wrote, its size and the time it took (`✗` with the reason when a stage fails, `·` for a skipped stage), and the summary. `--debug` adds every command that was run and keeps the `.work/` folder.

## 3. Stages

Stages run in this order; `--only` and `--skip` pick from them.

| Stage | Writes | Notes |
| :-- | :-- | :-- |
| `qr` | `.work/project/<board>.kicad_pcb` | Opt-in (`--qr TEXT` or `text` in `[qr]`). Copies the project folder into the work folder and replaces the marker boxes on the copy; the later board stages export from that copy. The project itself is never written. |
| `render` | `<base>-render.webp` | `kicad-cli pcb export glb` (3D models, pads, silkscreen; DNP parts left out) rendered by `bac-cad-preview` in the board view, rotated 22.5°/−22.5°: the shading, edge lines and X/Y/Z scale gizmo of the structure previews, cropped to the board, padded 10 %, squared and resized to 720 px, lossless WebP (§3.1). |
| `schematic` | `<base>-schematic.pdf` | Black and white, all sheets. |
| `pinout` | `<base>-pinout.webp` | `Edge.Cuts`, `F.Fab` and `F.Silkscreen` as a single black-and-white SVG, rasterized at 4× and scaled to 80 % of a 1920 × 1080 px transparent canvas. |
| `bom` | `<base>-bom.csv`, `…-bom-dev.csv`, `…-bom-flight.csv`, `…-bom-jlcpcb.csv`, `…-bom-issues.csv` | `kicad-cli sch export bom` with the scheme's columns (or the field list, labels and grouping from `[bom]`); a `Qty per footprint` field multiplies the quantity (§5.1). In the thin scheme with the part catalogs configured in `[catalog]` (passives, ICs, other), a second export (reference, quantity, value, footprint, `Manufacturer PN`, DNP, `Build`, `Qty per footprint`) is resolved against them and written as the dev and flight build BOMs, the JLCPCB assembly file and the issues list (§5). In the legacy scheme the plain export is all there is. |
| `ibom` | `<base>-ibom.html` | Opt-in (`--ibom`). Exports a `kicadxml` netlist and runs the InteractiveHtmlBom plugin (`script` in `[ibom]`) with the first Python that imports `pcbnew`: `python` in `[ibom]`, then `/usr/bin/python3`, then `python3`. Dark mode, pin 1 highlighted, KiCad's DNP attribute as the DNP source (the `BOM` field of 0.7 is gone from the library); the plugin's browser tab opens only with `--open`. The plugin takes a relative `--dest-dir` as relative to the board's folder, so it gets absolute paths. |
| `freeze` | `<project>-frozen-<build>/` next to the project folder | Opt-in (`--freeze dev` or `--freeze flight`); needs the thin scheme and the catalogs. Copies the project folder (backups, `.bak` files, caches and lock files left out) and writes the build's resolved `Manufacturer PN`, `LCSC` and `Digikey` into every placed symbol and board footprint; a part the `Build` field keeps out of the build gets the DNP attribute; `FROZEN.md` and two title-block comments record build, date, catalog versions and source commit (§5.2). A folder of that name is replaced. |
| `gerbers` | `gerber/` | Into an emptied `gerber/`: the board's copper layers (read from its `(layers …)` block, in stack order) plus `F.Paste`, `B.Paste`, `F.Silkscreen`, `B.Silkscreen`, `F.Mask`, `B.Mask`, `Edge.Cuts`; on a panel also `User.Comments` (V-cut lines). RS-274X without X2 attributes, 6 digits, KiCad extensions. Zone fills are exported as saved: `--check-zones` is never passed, so a panel's fills stay as the panelizer left them and a board's fills are the ones its designer last filled. |
| `drills` | `drill/` | Into an emptied `drill/`: Excellon, absolute origin, millimeters, decimal format. |
| `centroid` | `centroid/<base>-centroid.pos` | ASCII, millimeters, both sides in one file, SMD only, drill/place file origin. A part marked DNP in the schematic or on the board is left out, and a part the two disagree on is named (§3.3). |
| `step` | `<base>-model.step` | `--subst-models --force`; then the STEP header's `FILE_NAME` entity gets the file's name, and `author` and `organization` from `[metadata]` replace the placeholders KiCad writes there (`Pcbnew`, `Kicad`) when they are set (`bac_common.cad`). |
| `zip` | `<base>-<YYYY-MM-DD-HH-MM>.zip` | Renames the Gerber and drill files from kicad-cli's `<board stem>-<layer>` to `<base>-<layer>`, rewrites the paths inside the `.gbrjob` job file to match, and zips `gerber/`, `drill/` and `centroid/`. The timestamp is UTC. Refuses when `gerbers`, `drills` or `centroid` failed in this run. |
| `panel` | `<base>-panelized-<N>x<M>/` next to the project folder; `panelized-<N>x<M>/` in the output folder | Opt-in (`--panel PRESET`; `--only panel` alone means `auto`). Runs `kikit panelize` with the board's preset and then `render`, `gerbers`, `drills`, `centroid`, `step` and `zip` on the panel (§3.2). |
| `summary` | `releases/<vXrY>.md` in the board folder; with `--out-dir` in the output folder | Opt-in (`--release-summary`). A draft of the release summary with what the run knows filled in (§3.4). |

`<base>` is `<prefix>-<subsystem>-<name>-<vXrY>`, the same on every artifact of a run, with the revision of the board's title block (§4). Layer names in Gerber file names are KiCad's default names (`F_Cu`, `In1_Cu`, `F_Silkscreen`, `Edge_Cuts`): a layer the designer renamed in the board setup (`B.Cu MIX`) is mapped back to its default name, so a user layer name never puts a space into a Gerber file name. Two files that would get the same name are numbered `-2`, `-3`. A run into an output folder that exists replaces the render, plots and exports of the earlier run and adds its own ZIP; the earlier ZIPs stay.

A folder without a `.kicad_sch` file is a **panel**: the tool says so with a `!` line and proceeds; `schematic`, `pinout`, `bom`, `ibom`, `freeze`, `panel` and `summary` are skipped, `User.Comments` joins the Gerber layers, and the fills are exported as saved.

### 3.1 The Render

Board renders and structure previews are one family: the `render` stage exports the board as a GLB file and hands it to the renderer of `bac-cad-preview`, so a board gets the same shading with edge lines, the same framing and the same scale gizmo bottom left as a machined part. The view is the board view kicad-cli's render had (front side toward the viewer, rotated 22.5°/−22.5°, orthographic), so a render made by 0.9.0 lines up with the earlier ones.

Two colors do not come with the export and are set by the stage, and the renderer sets a third. The **solder mask** is the BAC green on every board by default, so the renders of a release look alike whatever the boards' stackups say; `--mask-color board` (or `mask_color = "board"` in `[render]`) takes the color named in the board's stackup (Board Setup → Physical Stackup), and a name or `#RRGGBB` sets one outright. Green is the BAC shade; the other names are close to KiCad's stackup colors. A stackup color the palette does not know renders green and the ✓ line says so. The **pads** take the color of the stackup's copper finish: gold for ENIG, ENEPIG, immersion gold and hard gold, copper for OSP or none, tin for everything else and gold for a board without a stackup entry. The **board edge** is FR4 laminate on every board (`bac-cad-preview` 0.6.1): KiCad writes the board body in the mask color, which gave red and white boards red and gray edges. The **silkscreen** keeps the color KiCad exports, the one named in the stackup (`bac-cad-preview` 0.6.2 reads it as the sRGB value it is; 0.6.1 rendered black silkscreen gray). `--debug` keeps the board's export as `.work/render.glb`.

The ✓ line names the triangle count, the gizmo's unit and any part kicad-cli found no 3D model for (`no 3D model for U502`) – such a part is missing from the picture until the footprint's model path or the KiCad model library is fixed. A footprint is named once, and only an English kicad-cli is understood. Tracks and zones are not exported: under the mask they would only tint it. Copper that is open to the air outside a pad (an exposed zone, a bare antenna trace) therefore renders in the mask color. A populated 85 × 85 mm board with 400'000 triangles takes about 20 s, most of it kicad-cli's export.

`--render kicad` (or `engine = "kicad"`) is the render of 0.8: `kicad-cli pcb render` at 2160 × 2160 px with the `legacy_manual` preset, zoom 0.8, side lights at 90°, framed the same way, without a gizmo; `--mask-color` has no effect on it.

### 3.2 The Panel

`--panel auto` makes the panel from the KiKit preset kept with the board: the one file matching `*panel*kikit*.json` in the project folder, the board folder or the nearest folder above it in the checkout, so boards of one kind can share a preset one level up. Two presets in the same folder are an error that names them; `--panel FILE` picks one. The size `<N>x<M>` is the one in the preset's file name (`interconnect-panel-5x5-kikit-v1.8-conf.json`), else the layout's rows by columns; a name and a layout with different numbers of boards are an error.

The panel becomes a project of its own next to the board's, `<base>-panelized-<N>x<M>/`, with the four files KiKit writes (`.kicad_pro`, `.kicad_pcb`, `.kicad_dru`, `.kicad_prl`). They are replaced on every run: change the preset, not the panel. KiKit runs with fixed ids, so an unchanged board gives unchanged files. A panel that fails, or that is open in KiCad, leaves the last one in place. The panel is made from the board with its QR code when `--qr` is given, and with the schematic's DNP parts marked (§3.3).

Its fabrication set goes into `panelized-<N>x<M>/` in the board's output folder, named `<base>-panelized-<N>x<M>-…`. `--skip` applies to it as well, and so does an `--only` that names one of its stages; `--only panel` makes the whole set, and with `--qr` the code too. The render and the STEP model of a large panel take the longest: a test panel of 20 boards with mouse bites took about two minutes for the two, so `--skip render,step` is the quick run. KiKit's fiducials (`KiKit_FID_…`) are in the panel's centroid file. The panel folder of a board with a `kicad<N>/` folder can also be given as `KICAD_DIR` and writes the same files, with the same `--tag` or `--patch` if there was one. A frozen project is not panelized, since its panel would replace the board's. 3D models kept in the project folder (`${KIPRJMOD}/…`) are pointed back to it.

Tested with KiKit 1.8.1 on KiCad 10.0.4.

### 3.3 DNP in the Schematic and on the Board

kicad-cli leaves a part out of the centroid file when its footprint is marked DNP, while the BOM comes from the schematic. After a DNP change without *Update PCB from Schematic* the two files disagree. The `centroid` and `panel` stages therefore compare both, through a netlist export, and name every part that differs:

- **DNP in the schematic only.** Left out of the centroid file and marked DNP in the panel. The stages work on a copy of the board; the project is not changed.
- **DNP on the board only.** Not in the centroid file, but in the BOM as a fitted part.

Either way, *Update PCB from Schematic* is the fix. A schematic that kicad-cli can't load fails the `centroid` stage, and with it the ZIP. The `Build` field (§5.1) plays no part here: for the centroid file of one build, run `--only centroid` with an `--out-dir` on its frozen project (§5.2).

### 3.4 The Release Summary

`--release-summary` writes a draft of `<board>/releases/<vXrY>.md` with the headings of the template in bac-design (`templates/hardware/release-summary-template.md`). Filled in are the revision and the title block's date, the subsystem, the links built from the `origin` remote and the release tag `<subsystem>-<name>-<vXrY>`, which files the output folder holds, the BOM's counts and catalog versions when the `bom` stage ran, and the panel. The status starts at `TESTING`. What the tool can't know keeps the template's `[brackets]`: overview, changes, compatibility, instructions, test report. The commit is that of the release tag; before the tag exists it reads `[hash]`, because the summary can't hold the hash of its own commit. A summary that exists is never touched, so delete a draft to have it written again. After a failed stage no draft is written. A frozen dev project is left as a choice in brackets, because the tool writes the folder and you zip it.

## 4. Names and the Config File

By default a board's artifacts go into its own release folder, `<board>/releases/<vXrY>/artifacts/` – the board folder is the one above `kicad10/` (any `kicad<N>/`) or above a frozen project, else the project folder itself – as bac-structure keeps its parts' artifacts; bac-hardware's `.gitignore` leaves everything under `releases/` out of git except the `vXrY.md` summaries. When the folder is in a checkout that does not ignore it, the run says so. With `--out-dir` or `root` in the config the output folder is `<root>/<base>/` instead, so two projects of the same name in different subsystems never share a folder; `root = "desktop"` gives the desktop (`$XDG_DESKTOP_DIR` or `~/Desktop`), the default before 0.11.0. The pieces of the scheme:

- **prefix** – `bac` (`prefix` in `[naming]`).
- **subsystem** – the folder below the hardware repository on the project's path: `.../bac-hardware/inhibit/deployment-switch/kicad10` gives `inhibit` (`hardware_root` in `[naming]` names the repository folder). A project outside that repository gets no subsystem and the prefix stands alone; so does a project folder that is the subsystem itself.
- **name** – the project's own kebab name: the `.kicad_pro` stem (or the board's) without the prefix and the trailing `-v<N>` token, so `bac-deployment-switch-v1` gives `deployment-switch` and the artifacts are `bac-inhibit-deployment-switch-v1r1-…`, never `bac-inhibit-bac-inhibit-…`. Without a usable stem the title block's title is slugified; the parent folder's name is the last resort.
- **vXrY** – the board's revision, on every artifact of the run, the schematic PDF and the BOMs too: the `v` token of the board title block's title (`… v1`, `v1.2`), else of the project's file name (`…-v1`), and the `rev` field normalized to `r<N>` (`1`, `r1`, `R 1` all give `r1`, `2.1` gives `r2.1`; other text becomes `r-<text>`). A `rev` of `v2r2.1` is the whole tag. `--patch N` appends `.N`, `--tag vXrY` replaces the tag. When the schematic's title block says something else, one line names both files; when no clean `vXrY` comes out, a warning says so.

`--init` writes `~/.config/bac/bac-kicad-generate-artifacts.toml` with every key and its default, and finds the InteractiveHtmlBom plugin where KiCad's plugin manager installs it (Linux, Windows, macOS). It never overwrites an existing file. Every key is optional; the tool runs without the file.

```toml
[output]
root = ""              # empty: the board's releases/<vXrY>/artifacts/; "desktop"; a folder; --out-dir overrides
timeout_s = 600        # per command

[naming]
prefix = "bac"
hardware_root = "bac-hardware"

[metadata]
author = ""            # into the STEP header in place of KiCad's placeholders
organization = ""

[render]
engine = "bac"         # or "kicad" (§3.1); --render overrides per run
mask_color = "default" # the BAC green; "board" for the stackup's color, or a name or #RRGGBB; --mask-color overrides

[bom]
scheme = "thin"        # or "legacy" (§5.3); --bom-scheme overrides per run
fields = ""            # kicad-cli --fields / --labels / --group-by; empty: the scheme's columns
labels = ""
group_by = ""

[catalog]
passives = ""          # folder with bac-passives-capacitors.csv and bac-passives-resistors.csv (§5)
ics = ""               # folder with bac-ics.csv
other = ""             # folder with bac-other.csv (connectors, switches, LEDs – the ICs' columns); all empty: the plain export only
                       # relative folders are read from the board's own checkout (§4.1): resources/catalog/ics

[ibom]
script = ""            # generate_interactive_bom.py; --init fills it in when the plugin is installed
python = ""            # empty: /usr/bin/python3, then python3

[panel]
kikit = ""             # KiKit's program for --panel; empty: kikit on PATH

[qr]
marker = "QR_MARKER"
text = ""              # default for --qr; the stage runs whenever a text is known
```

### 4.1 The Board's Own Checkout

A release often runs from a git worktree of the tagged state, next to the main checkout. Its artifacts have to come from that state, so the tool finds the board's checkout – the nearest folder above the project with a `.git` folder, or the `.git` file a worktree has – and takes two things from it:

- **The part catalogs.** A relative folder in `[catalog]` (`resources/catalog/passives`) is resolved against the checkout, per board; with relative folders the header says `catalog from each board's checkout` and every board shows its own `Catalog` line. This takes the config with relative folders – `passives = "resources/catalog/passives"`, `ics = "resources/catalog/ics"`, `other = "resources/catalog/other"`; absolute ones keep reading the folder they name. An absolute folder outside the board's checkout is named in a warning, and `--freeze` refuses it, since a frozen release has to come from its own state. A relative folder for a board in no checkout fails that board. The catalogs are read only for a board with a schematic when `bom` or `freeze` runs.
- **The KiCad library.** When the checkout has `resources/kicad-libraries/`, every program the tool runs gets `BAC_LIB_DIR` pointing there, so `kicad-cli` takes the 3D models – the STEP file, the render – from the same state as the board, not from the path KiCad's settings give `BAC_LIB_DIR` (footprints and symbols are part of the board and schematic files already). The board's `Library` line shows the folder; a checkout without the folder leaves the environment as it is.
- **The subsystem** (§4). A worktree folder rarely carries the name `hardware_root` gives (`bac-hardware`); where the path has no such folder, the folder below a checkout with `resources/kicad-libraries/` names the subsystem, so `~/bac/bac-hardware-swd/utilities/swd-breakout/kicad10` still gives `utilities`.

## 5. Build BOMs From the Part Catalogs

The schematic stays thin: a passive carries `Value` and `Footprint`, an IC its `Manufacturer PN`; the plain `…-bom.csv` has exactly those columns (`Reference`, `Qty`, `Value`, `Footprint`, `Manufacturer PN`, `DNP`, `Build`, `Datasheet` – the templates' BOM preset). Which part is bought for a given build is the catalogs' business – the Build a CubeSat part collections in `bac-hardware/resources/catalog/`: `passives/bac-passives-capacitors.csv` and `passives/bac-passives-resistors.csv` with one row per value, package and grade (`dev` for the commercial part at LCSC, `flight` for the AEC-Q200 part), `ics/bac-ics.csv` with the parts of a board grouped in slots (one function in one footprint: the `reference` part fitted on the board, `drop-in` alternatives, the `flight` candidate), and `other/bac-other.csv` – connectors, switches, LEDs, holders, spacers, crystals, discretes – in the ICs' columns. `examples/catalog/` holds a few rows of each. The reader and the resolver live in `bac_common.catalog` since 0.8.0, so `bac-kicad-maintain check --catalog` checks the same files. Name the folders in `[catalog]` (any of the three may stay empty; the 0.7 key `parts` is still read for `other`, with a warning; relative ones from the board's checkout, §4.1) and the `bom` stage writes, next to the plain export:

| File | Content |
| :-- | :-- |
| `<base>-bom-dev.csv` | One line per group of the schematic with the dev part: `#`, `Designator` (every designator of the group; kicad-cli's ranges such as `C3-C6` opened), `Qty`, `Value`, `Package`, `Tolerance` (`1 %`), `Rating` (a resistor's power, a capacitor's voltage, an IC's temperature range), `Dielectric`, `Height` (mm, where the catalog states one), `Manufacturer`, `Manufacturer PN`, `LCSC`, `Digikey`, `Catalog` (the row's id), `Status` (the catalog's word: `active`, `conditional`, `sourcing-open`; `unresolved` without a row), `Lifecycle` and `Verified` (ICs only), `Note` (what is text by nature: a condition, a difference to check, the candidate for the next board revision, the reason a line is unresolved), `DNP`. |
| `<base>-bom-flight.csv` | The same lines with the flight part. |
| `<base>-bom-jlcpcb.csv` | The dev build in JLCPCB's assembly format: `Comment` (the value of a passive, the MPN otherwise), `Designator`, `Footprint`, `LCSC Part #`; DNP lines left out. |
| `<base>-bom-issues.csv` | Every line a grade could not resolve, and every resolved row the catalog flags: `Designator`, `Grade`, `Kind` (`unresolved`, `lifecycle`, `unverified`), `Value`, `Footprint`, `MPN`, `Reason`. |

A **passive** (a reference `R…` or `C…`) is looked up by kind, value and package: the value in R-notation or SI (`4k7`, `4.7k`, `0.1u`, `100nF`, `2u2`, `0R`, `60R4`, `20m`), the package as the imperial code in the footprint name (`R_0603_1608Metric` → `0603`; a tantalum's `CP_EIA-3528-21` → `1411`). The row of the wanted grade with role `default` and status `active` wins; `shunt` and `jumper` rows match their values; an `alternative` row is taken when there is no `default` row, and `Note` says so; a `conditional` or `sourcing-open` row is taken with its status in `Status` and the condition in `Note`; a `proposal` row is never taken. A symbol with a `Manufacturer PN` that is itself a released catalog row of the wanted grade takes that row. A DNP line is resolved like any other (a part left off the dev build may be fitted in flight) and marked in the `DNP` column; only the JLCPCB file leaves it out. An unresolved line has `Status` `unresolved`, the reason in `Note`, and keeps the schematic's value, so the file is complete even when the catalog is not.

An **IC or part** (any other reference with a `Manufacturer PN`) is looked up by that number, in the ICs first and the other parts second. For the dev build it is the schematic's part with the catalog's LCSC and DigiKey numbers (an `alternative` row says so). For the flight build the slot's `flight` row replaces it when its `compat` is `drop-in`; with `drop-in-behavior` it replaces it and `Note` carries the catalog's `difference` to check; with `footprint-only` or `different-footprint` the board has to change first, so the reference part stays and `Note` names the candidate for the next board revision. A reference part that is itself qualified (`aec-q100`, `aec-q101`, `aec-q102`, `aec-q200`, `enhanced-product`, `space`) stays in the flight build, with the slot's flight row named in `Note` when there is one (the catalog's rule 3); so does one whose qualification is `accepted` – a connector, a spacer, a part with no qualified variant that is fitted to flight builds by decision –, the same way, with `Note` `accepted reference stays`; a slot with neither goes to the issues list. A symbol that already carries the slot's flight part keeps it. An IC row's `lifecycle` and `verified` are columns of their own; a row with `nrnd` or `verified` false is taken and listed in the issues file as flagged, an `obsolete` row is refused like a part the catalog does not have (the catalog's rules 4 and 5). A number neither file knows, and a symbol without `Manufacturer PN` that is not a resistor or capacitor (a switch, a connector), is an issue in both grades.

The ✓ line counts: `9/11 dev, 8/11 flight resolved, 5 issues, 3 without LCSC` (`2 flagged` joins when there are any) – issues are lines without a row, flagged are resolved rows the catalog marks `nrnd` or unverified, and the last are dev lines in the JLCPCB file without an LCSC number. The columns the stage reads are `grade`, `value`, `package`, `role`, `status`, `manufacturer`, `mpn`, `lcsc`, `digikey`, `notes`, `tolerance`, `power_w` or `voltage_v`, `dielectric`, `height_max_mm` of a passive and `temp_min_c`, `temp_max_c`, `slot`, `role`, `compat`, `qualification`, `lifecycle`, `verified`, `manufacturer`, `mpn`, `lcsc`, `digikey`, `difference` of an IC; a file missing one of the required columns, or a folder without its files, stops the run before the first project (when any folder is relative, the folders are read per board and such a file fails that board). The resolution export goes to `.work/bom-resolve.csv` and is removed with the work folder (kept with `--debug`).

### 5.1 Build and Qty per Footprint

Two symbol fields shape the lines. **`Build`** – `dev` or `flight` – says a part is fitted in that build only (the EPS module landing headers `61300811821`, dev only; flight modules are soldered directly); a symbol without it is in both. In the other build's BOM the line is marked `DNP` with `dev build only – not fitted in flight` in `Note`, not resolved for that build and not an issue there (the ✓ line counts it as `not fitted` and takes it out of that build's denominator), and the JLCPCB file (the dev build) leaves out a flight-only part; any other value is a usage error naming the reference. **`Qty per footprint`** says how many parts one placed footprint takes (the EPS module landing pad carries `4` for its four 1 × 8 sockets); the quantities of the plain export and the build BOMs are multiplied by it (J401 + J601 → 8 × `61300811821`), the JLCPCB file lists designators and is not. Empty means 1; anything that is not a whole number is a usage error naming the reference. The plain export reads the field through a trailing column the stage adds and removes again, so `[bom] fields` need not name it.

### 5.2 The Frozen Project

The thin project leaves the part choice to the catalogs, which is right while a board is in development. For a release, an assembler or an archive, `--freeze dev` or `--freeze flight` writes `<project>-frozen-<build>/` next to the project folder (a sibling, so `${KIPRJMOD}/..` library paths keep working): a copy of the folder without backups, `.bak` files, caches and lock files, in which every placed symbol and every board footprint whose line the build resolves carries `Manufacturer PN`, `LCSC` and `Digikey` (existing fields are set, missing ones added hidden after the last property; no "Update PCB from Schematic" needed), `Value` stays as the designer wrote it, and a part the `Build` field keeps out of the build gets KiCad's DNP attribute in the sheet and on the board. The first two free comment slots of every title block take `Frozen flight build 2026-11-05 (bac-kicad-generate-artifacts 0.8.0)` and `Catalogs passives 0.3.7, ics 0.5.1, other 0.5.1; source d0923075` (the catalog versions from the folders' README histories, the commit from `git rev-parse` with `+` when the tree is dirty, `unknown` without git); `FROZEN.md` next to the project files repeats them with the lines that stayed unresolved, the rows the catalog flags, the parts not fitted and the references resolved in the schematic but missing on the board. The ✓ line counts symbols and footprints written, parts DNP by `Build` and unresolved lines. A folder of that name from an earlier run is replaced; one open in KiCad (a lock file) stops the stage. The stage needs the thin scheme and the catalogs (a run without them, or `--only freeze` without `--freeze`, is a usage error before the first project; `--freeze` with a stage list that leaves `freeze` out is warned about); it runs its own resolution export, so `--only freeze` works on its own. A frozen folder is not accepted as a source. Sheets whose title block has no two free comment slots are listed in `FROZEN.md`. An `R…`/`C…` line the passives catalog does not match but whose `Manufacturer PN` the ICs or other-parts file knows (an NTC, a resistor network) resolves through that number.

### 5.3 The Legacy Scheme

A project from before the catalogs – the symbols carry `Manufacturer`, `Manufacturer PN`, `Package`, `Tolerance`, `R Rated Power`, `C Class`, `C D Rated Voltage` and `Notes` themselves – runs with `--bom-scheme legacy` (or `scheme = "legacy"` in `[bom]`): the plain export has the 0.7 columns (`#`, `Designator`, `Qty`, `Manufacturer`, `Manufacturer PN`, `Value`, `Package`, `Tolerance`, `R Rated Power`, `C Class`, `C D Rated Voltage`, `Notes`, `DNP`, `Digikey URL`; `Alternative parts` is gone), no catalog is read, and the dev, flight, JLCPCB and issues files are not written; `--freeze` is refused. A thin-scheme run on a project whose sheets carry `C Class` or `R Rated Power` prints a hint. The interactive BOM and the centroid file read KiCad's DNP attribute in both schemes, so a legacy project's `BOM` and `DNP` fields no longer matter. An explicit `fields`/`labels`/`group_by` in `[bom]` overrides the scheme's columns either way.

## 6. QR Code

Place a square text box (`gr_text_box`) with the text `QR_MARKER` on the board where the code should go, on any layer. With `--qr TEXT` (or `text` in `[qr]`) the `qr` stage replaces every such box with the QR code for the text: one filled zero-width `gr_rect` per dark module, the module size the box's side divided by the code's size, error correction level L, the smallest version that holds the text, no quiet zone (leave room around the box). On a back layer the code is mirrored left to right so it reads correctly when the board is turned over. A box that is not square gets the code centered in the square of its shorter side. `${TITLE}`, `${REVISION}`, `${COMPANY}`, `${ISSUE_DATE}` and `${COMMENT1}` … `${COMMENT9}` in the text are replaced from the board's title block, so `--qr '${COMMENT4}'` encodes the bac.page link the deployment switch carries in its fourth comment.

The stage works on a copy of the project folder in `.work/project/` (backups, `.bak` files, lock files and caches left out) and the later board stages of the same run export from that copy, so the render, Gerbers and STEP carry the code while the project itself is untouched; the copy is removed with `.work/` at the end of the project (kept with `--debug`, ignored by the next run). A box must sit at 0° or 180°; a rotated one is an error. When the modules come out smaller than 0.2 mm the ✓ line says so, since most fabs cannot print finer silkscreen. 3D model paths relative to `${KIPRJMOD}` resolve inside the copy, so models stored next to the project are found; models referenced relative to a folder outside the project are not. No board of the Build a CubeSat project carries a marker yet; the deployment switch fixture under `tests/fixtures/` does.

The stage is a reimplementation of Emil Fresk's [kicad-qr-inserter](https://github.com/korken89/kicad-qr-inserter) (MIT), which does the same with the `pcbnew` Python module. This version reads and edits the board through `bac_common.sexp`, so it needs no KiCad Python and changes nothing in the file but the marker boxes.

## 7. Fixtures and Tests

`tests/fixtures/deployment-switch/kicad10/` is the BAC deployment switch (KiCad 10 format, one sheet, two footprints, 4.8 × 8.7 mm) with a `QR_MARKER` text box added on `B.SilkS`; it is the live fixture for a run with the installed KiCad. `tests/fixtures/eps/` holds a hand-written four-layer project with renamed inner layers, a hierarchical sheet and two marker boxes, and a schematic-less copy of it as a panel with a V-cut line on `User.Comments`. `kicad-cli` is not needed to run the tests: a stand-in runner writes the files each subcommand would produce, a small board GLB among them, which the render stage then renders. The 187 tests cover the output folder (the board's release folder by default, `--out-dir` and its old name, `root = "desktop"`, the warning when git does not ignore it, a project kept in its board folder, a dry run writing nothing), the board's checkout (relative catalogs from a worktree, two boards from two checkouts in one run, an absolute folder outside it named and refused by `--freeze`, `BAC_LIB_DIR` passed to the programs, the subsystem from a worktree, no catalog read without a BOM), the title block and version tags, the naming, the layer map and the rename pass including the job file, the QR geometry front and back, every stage, the two render engines and the mask colors, the command line and the config, the build BOMs with `Build` and `Qty per footprint`, the two schemes, the frozen project, the panel (preset, project folder, fabrication set, a stand-in for KiKit), DNP between schematic and board, and the release summary (the catalog reader's own 49 tests are in `bac-common`). The synthetic project places two resistors, a CAN transceiver and a module landing pad (`Build` `dev`, `Qty per footprint` `4`) for the BOM and freeze tests.

A run on the deployment switch with kicad-cli present looks like this:

```sh
bac-kicad-generate-artifacts --out-dir ~/Desktop/releases --qr '${COMMENT4}' tests/fixtures/deployment-switch/kicad10
```

## 8. Changes Against 0.4.2 and 0.5.0

0.6.0 merges the two earlier lines: the stage architecture, `--only`/`--skip` and the parsing tests of the 0.5.0 candidate of 2026-05, and the behavior of the installed 0.4.2 (panel mode, the rename pass, UTC timestamps, dry run, summary). On top of that: the package moves onto `bac-common` (Rich output, standard flags, config and `--init`, error boundary); the output folder and the artifacts are named after the project's own name instead of the parent folder (`adcs/magnetorquer-placeholder-XY/1U/kicad9` was `bac-adcs-1U-…`) and the prefix no longer doubles; renamed layers no longer leave spaces in Gerber names; the `.gbrjob` file is rewritten with the renamed paths; the stem is removed from the front of a file name only; collisions count up instead of clobbering `-dup`; a dry run creates nothing; kicad-cli's help text is no longer probed (10.x is the target); the STEP header carries name, author and organization; `--open` replaces the unconditional launch of the file manager and GerbView; `--patch` replaces `--pcb-patch-rev` and `--schematic-patch-rev`; panel mode proceeds after its warning instead of prompting (`-y` is gone); `--keep-work` is gone, `--debug` keeps the work folder; the iBOM plugin path and interpreter come from the config instead of `--ibom-script` and `--ibom-python`, and the plugin runs with `--no-browser` unless `--open`; a project outside the hardware repository gets no subsystem instead of `unknown`; the WebP encoder is Pillow instead of `cwebp`; a failing stage prints a ✗ line on stdout and marks the project but the remaining stages still run (the top-level `ERROR` line is still stderr); the `kicad` launcher is no longer tried when `gerbview` is missing; `gerber/`, `drill/` and `centroid/` are emptied before an export and the STEP export passes `--force`, so a re-run replaces instead of accumulating. The QR stage is new.

## 9. Development

```sh
uv run pytest tools/bac-kicad-generate-artifacts
uv run ruff check tools/bac-kicad-generate-artifacts
```

Modules: `cli` (parser, the per-project loop, output), `project` (discovery, title block, tags, names, layers, the rename pass), `stages` (the fourteen stages and their selection), `render` (the GLB export's options, the mask and finish colors from the stackup, the call into `bac_cad_preview`), `bom` (the resolution export, `Build` and `Qty per footprint`, the four build files), `freeze` (the frozen project: the copy, the fields by span, the DNP attribute, the title-block comments, `FROZEN.md`), `panel` (the preset, the KiKit call), `placement` (DNP in the schematic against the board), `summary` (the release summary), `qr` (marker search and rectangle generation on `bac_common.sexp`), `runner` (program discovery, the subprocess wrapper with dry run and timeout), `config` (settings and the `--init` template).

## 10. Adapting for Your Own Project

Set `prefix` and `hardware_root` in `[naming]` to your organization's prefix and the name of the folder your hardware projects live under, or leave `hardware_root` pointing at a folder that does not exist to get `<prefix>-<name>-<vXrY>` without a subsystem. Put your name and organization into `[metadata]`. Set `scheme` in `[bom]` to `legacy` if your symbols carry their part data, or replace the field list with the symbol fields your library uses (`${ITEM_NUMBER}`, `${QUANTITY}` and `${DNP}` are KiCad's built-in columns). Leave `[catalog]` empty unless you keep part collections in the shape of §5; the resolver reads `Value`, `Footprint`, `Manufacturer PN`, `Build` and `Qty per footprint`, so a library that names the MPN field differently needs `RESOLVE_FIELDS` in `bom.py` changed; the frozen project writes `Manufacturer PN`, `LCSC` and `Digikey` (`FIELDS` in `freeze.py`). Boards whose title reads `<something> v<N>` with a numeric `rev` get clean `vXrY` tags; anything else still works but produces `r-<text>` or `v-unknownr-unknown`. The render camera and the pinout layers are constants at the top of `stages.py`; the mask and finish palettes are in `bac_cad_preview.gltf`.

## 11. License

MIT, like the rest of bac-utils. The QR stage follows Emil Fresk's kicad-qr-inserter (MIT, © 2024 Emil Fresk) in its approach; no code of it is included.

## 12. Version History

| Version | Date | Change |
| :-- | :-- | :-- |
| 0.12.0 | 2026-12-30 | `--panel PRESET` makes the panel project `<base>-panelized-<N>x<M>/` from the board's KiKit preset and its fabrication set in `panelized-<N>x<M>/` of the output folder (§3.2). One revision tag per run: the schematic PDF and the BOMs take the board's tag instead of the schematic's own, `rev` reads `2.1` and `v2r2.1`, the `v` falls back to the project's file name, and `--tag` sets the tag (§4). The centroid file leaves out parts that are DNP in the schematic only, and every part the schematic and the board disagree on is named (§3.3). `--release-summary` drafts `releases/<vXrY>.md` (§3.4). A panel folder given by itself now writes into the board's release folder. 187 tests. |
| 0.11.0 | 2026-12-10 | The default output is the board's own release folder, `<board>/releases/<vXrY>/artifacts/`, as in bac-structure, instead of the desktop; bac-hardware's `.gitignore` already keeps it out of git, and a run says so when a checkout does not ignore the folder. The QR and freeze copies of a project leave its `releases/` folder out. `--out-dir DIR` names another root (`--desktop` stays as its old name), and `root = "desktop"` in `[output]` gives the old default. 159 tests. |
| 0.10.0 | 2026-12-08 | The board's own checkout (§4.1): relative `[catalog]` folders resolve against it, so a release from a worktree takes that worktree's catalogs (the SWD Breakout v1r1 release read them from `~/bac/bac-hardware`) – set the three folders relative to use it; an absolute folder outside the checkout is named in a warning and refused by `--freeze`. Every program run gets `BAC_LIB_DIR` pointing at the checkout's `resources/kicad-libraries`, so the 3D models come from the same state as the board. A worktree folder not named `bac-hardware` still gives the subsystem. The catalogs are read only when a board's `bom` or `freeze` runs. The README's `--qr` example names `bac.page/dsw-v1`, the short link printed on the Deployment Switch, which exists since 2026-12-08. 150 tests. |
| 0.9.2 | 2026-12-08 | `--debug` keeps the board's GLB export in `.work/render.glb`; 0.9.0 removed it even then. Needs `bac-cad-preview` 0.6.2: black silkscreen renders black (§3.1). 140 tests. |
| 0.9.1 | 2026-12-06 | Needs `bac-cad-preview` 0.6.1: the board edge in the render is FR4 laminate instead of the mask color KiCad gives the whole body (§3.1). 139 tests. |
| 0.9.0 | 2026-12-05 | The render comes from the BAC renderer: the stage exports the board with `kicad-cli pcb export glb` and `bac-cad-preview` 0.6.0 renders it, so a board render has the shading, edge lines and X/Y/Z scale gizmo of the structure previews, in the same board view and framing as before (§3.1). `--render kicad` and `engine` in `[render]` keep kicad-cli's own render. `--mask-color` and `mask_color` in `[render]`: the BAC green on every board by default, `board` for the stackup's color, or a name or `#RRGGBB`; the pads take the color of the stackup's copper finish. The ✓ line names parts kicad-cli found no 3D model for. The `freeze` and `qr` copies leave `*.bak` files out – a frozen project of 0.8 carried the `.kicad_sch.bak` files lying next to the sheets. Needs `bac-cad-preview` 0.6.0, which brings numpy, trimesh, networkx and lxml into the install. 139 tests. |
| 0.8.2 | 2026-12-02 | kicad-cli's grouped export writes three or more consecutive designators as a range (`C3-C6`, `R807-R817`), which was read as one designator. `--freeze` now writes the part fields into every part of a range – the frozen projects of 2026-11-06 and 2026-12-01 left them out and listed the ranges under "Resolved in the Schematic but Not on the Board" – and gives every part of a range the `Build` field keeps out the DNP attribute, which a range did not get; the JLCPCB file names each designator, so it matches the placement file; the dev, flight and issues files list the designators one by one. Part numbers and quantities in the dev and flight files were right before. Needs `bac-common` 0.6.1. |
| 0.8.1 | 2026-11-28 | `FROZEN.md` is written with Title Case headings (Catalog Versions, Not Fitted in …, Flagged by the Catalog, Resolved in the Schematic but Not on the Board, Title Blocks Without the Two Comment Lines). American spelling in comments and docstrings. |
| 0.8.0 | 2026-11-05 | The BOM scheme: `thin` (the default; the plain export has the templates' columns plus `Build`) and `legacy` for projects whose symbols carry their part data (`[bom] scheme`, `--bom-scheme`; no catalog resolution, `--freeze` refused, a hint on a thin run that meets legacy fields; §5.3). The `Build` field (`dev`/`flight`, absent = both) and `Qty per footprint` (quantities multiplied, a non-integer is a usage error naming the reference; §5.1). The `freeze` stage: `--freeze dev|flight` writes `<project>-frozen-<build>/` next to the project with `Manufacturer PN`, `LCSC` and `Digikey` on every resolved symbol and footprint, the DNP attribute on `Build`-excluded parts, two title-block comments and `FROZEN.md` (§5.2). The interactive BOM reads KiCad's DNP attribute instead of the `BOM` field. The catalog reader and resolver moved to `bac_common.catalog`; the third collection is `other` (`[catalog] other`, `bac-other.csv`, `resources/catalog/{passives,ics,other}`; the key `parts` is read once more with a warning). `examples/catalog/other/` renamed, the `TMUX1309ABQBR` reference and the `61300811821` socket rows added; 129 tests here, the catalog's 49 in `bac-common`. |
| 0.7.2 | 2026-10-29 | A catalog row with `qualification` `accepted` – a connector, switch or spacer with no qualified variant, fitted to flight builds by decision – stays in the flight build like a qualified one, with `Note` `accepted reference stays`, so its flight issue closes per decision; `aec-q102` (LEDs) counts as qualified. The example parts rows follow the verified catalog. |
| 0.7.1 | 2026-10-28 | `[catalog] parts` names a third collection, `bac-parts.csv` in the ICs' columns, for the connectors, switches, LEDs, holders, spacers, crystals and discretes a board carries; resolved by the IC rules after the ICs. From the first live run on the MCU carrier: every passive and IC resolved, the nine remaining dev issues were exactly these. |
| 0.7.0 | 2026-10-28 | The `bom` stage resolves the schematic against the part catalogs (§5): `[catalog]` names the folders of `bac-passives-*.csv` and `bac-ics.csv`, a second export with fixed columns is matched by value and package (passives) or manufacturer part number (ICs, by slot and compatibility), and `…-bom-dev.csv`, `…-bom-flight.csv`, `…-bom-jlcpcb.csv` and `…-bom-issues.csv` are written next to the unchanged plain export. Without `[catalog]` nothing changes. `examples/catalog/` with a dozen rows; 50 new tests. |
| 0.6.2 | 2026-10-24 | The `--qr` example in the README names the live short link, `bac.page/deployment-switch-v1` (`dsw-v1` never existed); the `--help` epilog's example encodes `${COMMENT4}`, the title-block comment the deployment switch keeps its link in. No change to the tool. |
| 0.6.1 | 2026-10-07 | The output folder is named like the artifacts (`bac-inhibit-deployment-switch-v1r1/`, was `deployment-switch-v1r1/`), so two projects of one name in different subsystems no longer share a folder. From the first live run: the iBOM plugin gets absolute paths (it resolves `--dest-dir` against the board's folder), the program lookup happens at call time, `--init` keeps its `[table]` names. |
| 0.6.0 | 2026-10-06 | Rebuilt on `bac-common` as `tools/bac-kicad-generate-artifacts` in bac-utils, merging the 0.5.0 architecture with the 0.4.2 behavior (§8). New: the `qr` stage, STEP header metadata, `--open`, `--patch`, `--init`/`--config`, the name from the project stem, Gerber names without spaces, `.gbrjob` rewrite, kicad-cli 10 targeted directly, Pillow instead of `cwebp`. Fixtures: the deployment switch and a synthetic project with a panel; 110 tests. |
| 0.5.0 | 2026-05 | Candidate (never installed): `Config`, `Runner`, `Plan` and `Stage` architecture, `--only`/`--skip`/`--verbose`, 48 tests of the pure functions. |
| 0.4.2 | 2026-08-06 | Panelized boards: also skip the pinout WebP export. |
| 0.4.1 | 2026-08-06 | Panelized boards: include the `User.Comments` layer in the Gerber export (V-cut lines). |
| 0.4.0 | 2026-08-06 | Guideline alignment: `-v`/`--version`, `--dry-run`, hidden `--debug`, semantic glyphs instead of emojis, errors to stderr, run summary, UTC hyphenated ZIP timestamp, branded header, `pyproject.toml` packaging. Panelized-board detection with confirmation prompt (`--yes` bypass) and explicit no-re-pour guard on Gerber export. Gerber/drill files renamed to the BAC artifact scheme. |
| 0.3.x | – | Prior iterations: multi-directory processing, iBOM export, patch-revision flags, centroid and STEP export. |

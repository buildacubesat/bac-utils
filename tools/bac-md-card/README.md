# bac-md-card v0.2.1

Build a CubeSat – renders Markdown as transparent overlays for the devlog, at 3840 × 2160: a card that fills the screen, a card beside a window for video or stills, or the credits – a centered column or a card on half the frame. The look is the lower thirds' (Graphite Well dark, paper light, the kicker and mono eyebrow); the fonts and tokens are the guides' (bac-design `fonts/`, `bac-design-tokens`), drawn by WeasyPrint as in `bac-design-export`, and the PDF is rasterized by PDFium with its transparency. BAC VSE Tools (`blender/bac-vse-tools`, Add Markdown) runs it and brings the pages into the edit.

## 1. Install

```sh
uv run --no-sync bac-md-card notes.md          # from the bac-utils checkout
uv tool install ./tools/bac-md-card            # or as a standalone tool, for Blender's Add Markdown
```

WeasyPrint needs Pango 1.44 or newer from the system, as for `bac-design-export`. The fonts come from the bac-design checkout: given with `--design`, else found above or beside the Markdown file or the current folder, else `BAC_DESIGN` from the environment, else `~/bac/bac-design` – so a file from anywhere (Downloads) works, and so does a start from Blender. A page takes about a second; the first run also cuts the static Nunito Sans weights into `~/.cache/bac-design-export/fonts/`.

## 2. Usage

```
bac-md-card FILE [--layout full|left|right|credits|credits-left|credits-right] [--theme dark|light] [--design PATH] [-o DIR] [--force] [--watch] [--dry-run] [-l]
```

| Flag | Meaning |
| :-- | :-- |
| `--layout` | `full` (default): the card fills the screen inside a 192 px margin. `left`, `right`: the card on that side, a 16:9 window on the other. `credits`: a centered column on transparency, one tall image. `credits-left`, `credits-right`: the credits on the side card, the other half of the frame free; more names run on to more pages, and `card.png` is the empty card |
| `--theme` | `dark` (default, Graphite Well) or `light` (paper) |
| `-o`, `--out-dir` | Where to write; default `<file>.cards/<layout>-<theme>/` beside the Markdown |
| `--force` | Render even when the images are current (a source hash over the text, the layout, the theme, the stylesheet and the version) |
| `--watch` | Render again whenever the file changes, until Ctrl+C; Blender reloads the images |

Exit codes: `0` written or current, `1` a card failed or no bac-design checkout was found, `2` bad arguments.

## 3. The Markdown

CommonMark with tables, as in the guides. Optional front matter sets the eyebrow:

```markdown
---
eyebrow: EPS · v2r2
---
# Battery Contact PCB

The battery contact board carries the **two 18650 cells** of the EPS.

---

## Second Page
```

The eyebrow goes above the first `# Title`, after the yellow kicker. A `---` line in the body starts a new page; long text runs on to new pages by itself. In the credits, each `##` is a section with a kicker (Patreon, Ko-fi, YouTube Members, Thanks), `###` a tier, and list items are names in rows – three to a row in the column, centered, two on the half-frame card. On the card, a `---` line chooses where a page ends.

### Diagrams

A fenced `d2` block is drawn as a [D2](https://d2lang.com) diagram in the card's fonts and colors (Nunito Sans; ink, paper and the surfaces of the look; BAC yellow as D2's accent, or any color set in the diagram):

````markdown
```d2
direction: right
cells: Cells
steps: {
  charger: { mppt: MPPT charger; cells -> mppt }
  battery: { bat: Battery {shape: cylinder}; mppt -> bat }
}
```
````

A diagram with `steps` builds up over pages: the page it is on is repeated once per board – the root, then each step – with the diagram a step further each time, so the edit cuts through the build-up with the page timing it already has. All boards of a diagram share one scale and one left edge, so what is already there stays where it is. A diagram is enlarged up to 4× (labels at 64 px) and fits the card's width and 62 % of its height; in the narrow card beside a window, `direction: down` reads better than a wide one.

This needs the `d2` program on the PATH: one binary from the [D2 releases](https://github.com/terrastruct/d2/releases), no browser and no Node.js; `BAC_D2` names another place, and `~/.local/bin/d2` is found too. Without it, a card with a `d2` block stops with that hint; cards without diagrams do not need it. resvg draws the SVG (WeasyPrint cannot draw D2's output). The look's colors go in as D2 `theme-overrides`; a diagram's own `vars.d2-config` wins over them. Imports resolve from the Markdown file's folder. Scenarios and layers are not shown, only the root and the steps.

## 4. Output

`page-01.png`, `page-02.png` … with alpha, and `card.json`:

| Key | Meaning |
| :-- | :-- |
| `layout`, `theme`, `size` | As rendered; `size` is the frame, 3840 × 2160 |
| `pages`, `page_size` | The images, in order, and their size (the credits image is taller than the frame) |
| `window` | `[x, y, width, height]` of the window in pixels from the top left, for `left` and `right`; `null` otherwise |
| `motion` | How BAC VSE Tools moves the images: `pages` (Markdown: cuts, a fade at the ends), `credits-scroll` (the column rises in and scrolls if taller than the frame), `credits-pages` (the card rises in, pages cross-fade) |
| `card` | For the half-frame credits: `card.png`, the empty card that shows while one page fades out and the next fades in; otherwise `null` |
| `source_hash` | What the images were made from; a run with the same hash writes nothing |

## 5. License

MIT. The cards carry the BAC Marks' rules where they show them (BAC Trademark Policy); the fonts are under the SIL OFL 1.1.

## 6. Version History

| Version | Date | Change |
| :-- | :-- | :-- |
| 0.1.0 | 2026-12-02 | First version: the four layouts, dark and light, `--watch`, `card.json` for BAC VSE Tools. |
| 0.2.0 | 2026-12-14 | D2 diagrams from fenced `d2` blocks, in the BAC fonts and colors, drawn by the `d2` program; a diagram's steps become pages. The eyebrow repeats above every `# Title`. New dependency: `resvg-py`. |
| 0.2.1 | 2026-12-20 | The bac-design checkout is also found through `BAC_DESIGN` and at `~/bac/bac-design`, as this README already said: Add Markdown with a file outside `~/bac` stopped with "No bac-design checkout found". 1 new test. |

# bac-cad v0.1.2

Build a CubeSat – the shared library for scripted FreeCAD parts. It holds what every BAC CAD repository needs besides its own part modules: geometry helpers, anodize compensation, settings from the environment, export with mesh checks, geometry fingerprints and the script guard for `freecadcmd`.

Lifted from the bac-kit-case port (`geom.py`, `circles.py`, the export and settings code of its `build_all.py`) and generalized. The code runs inside FreeCAD's own Python, which can't install packages, so CAD repositories vendor a tagged copy of `src/bac_cad/` (for example `bac-structure/vendor/bac_cad/`). Only `finish`, `settings`, `chain` and `fingerprint` import without FreeCAD; they are what the tests here cover, `fingerprint.measure()` with stand-in shapes.

## 1. What It Provides

| Module | Contents |
| :-- | :-- |
| `bac_cad.finish` | `Finish(coating, growth, name)`: finished sizes to machining sizes for anodized parts – `body()`, `cut()`, `face()`, `convex()`, `concave()`, `chamfer()`, `masked`; `Finish.NONE` (finished geometry), `PRESETS` `dev` (Type II, 15 µm) and `flight` (Type III, 25 µm), `Finish.parse()` for `none`, a preset name or a coating in µm, `tag()` for file names |
| `bac_cad.geom` | `solid()` (one valid solid or `BuildError`), `fillet()` and `chamfer()` with retries, `healed()`, `unmeshed()`; outlines from segments and three-point arcs (`seg`, `arc3`, `poly`, `rrect`, `face`), `chain_wire()`/`chain_prism()`/`chain_edges()` for tangent line–arc chains, `ruled()`/`ruled_stack()` lofts, `bore()` along any axis, `halfspace()` for planar cuts; `add()`/`hide()` for documents |
| `bac_cad.chain` | Filleted polylines: corner points and a radius per corner to lines and true arcs, behind `chain_wire()` (pure Python) |
| `bac_cad.circles` | Closed outlines of circles joined by their common tangents, like a belt around pulleys (pure Python) |
| `bac_cad.settings` | `env_str()`, `env_float()`, `env_int()`, `env_bool()`, `env_choice()`, `env_list()` with `SettingError` naming the variable: `freecadcmd` mangles command-line arguments, so builds take their settings from the environment |
| `bac_cad.export` | `step()` with the part name as label, `stl()` and `threemf()` through `mesh()`, which retries on the healed solid and refuses a mesh with open edges, `document()` for an FCStd file |
| `bac_cad.fingerprint` | `measure()` (solid count, volume, area, bounding box, center of mass, face counts by surface type; the center of mass is the volume-weighted center of the solids, `center_of_mass()`, since a `Part.Compound` has none of its own), `compare()` within STEP round-trip tolerances (1e-3 mm on lengths, 1e-6 relative on volume and area), `load()`/`dump()` as JSON: a released variant's geometry can't change without a version bump |
| `bac_cad.run` | `guarded(main)`: exits 1 on an exception and 0 otherwise (`freecadcmd` exits 0 either way); `say()` prints and flushes to the real console, also from the FreeCAD GUI and on an ASCII locale |

## 2. Usage

A part module builds from finished sizes and passes every size through one `Finish`:

```python
import Part
from FreeCAD import Vector as V

from bac_cad import geom
from bac_cad.finish import Finish


def build(finish=Finish.NONE):
    w = finish.body(12.5)  # outer size, both faces coated
    d = finish.cut(3.5)  # hole
    block = Part.makeBox(w, w, 50)
    hole = geom.bore(V(w / 2, w / 2, 0), V(0, 0, 1), d / 2, -1, 51)
    return geom.solid(block.cut(hole), "block")
```

The build script runs under `freecadcmd` with `vendor/` on `sys.path`:

```python
from bac_cad import export, settings
from bac_cad.finish import Finish
from bac_cad.run import guarded, say


def main():
    finish = Finish.parse(settings.env_str("FINISH", "none"), settings.env_float("GROWTH", 0.5))
    shape = build(finish)
    export.step(shape, f"out/block-{finish.tag()}.step", "block")
    say(f"block {shape.Volume:.2f} mm3")


guarded(main)
```

To vendor a release, copy `src/bac_cad/` of the tag into the CAD repository's `vendor/bac_cad/` and note the version there.

## 3. Anodize Compensation

All dimensions in part modules are finished (drawing) sizes. Anodizing grows each surface outward by `g = growth × coating`, so each surface is machined `g` into the material: a material size between two coated faces shrinks by `2g`, a cut size grows by `2g`, a single face moves `g` towards the material, convex radii shrink by `g` and concave ones grow by `g`, positions of holes and symmetry planes stay. `growth` defaults to 0.5, the textbook share for sulfuric anodizing; set it to what the anodizer measures. Tap drill holes and masked surfaces use `finish.masked` and stay at their finished size.

## 4. Version History

| Version | Date | Change |
| :-- | :-- | :-- |
| 0.1.2 | 2026-12-09 | `fingerprint.compare()` allows 1e-3 mm on the bounding box and the center of mass (was 1e-4 mm): the EPS Heatsink Upper v1r3 release STEP came back 0.00011 mm off after a STEP round trip, the same part. Volume and area keep their relative 1e-6. 14 tests. |
| 0.1.1 | 2026-12-08 | `fingerprint.measure()` works on a `Part.Compound`: FreeCAD 1.1 gives a compound no `CenterOfMass`, so 0.1.0 raised `AttributeError` on most built or imported parts. The center of mass is now the single solid's own, or the center of several solids weighted by their volume (an inside-out solid by its absolute volume; `center_of_mass()`), and the bounding-box center without solids – for a single solid the same value as before. bac-structure, which measured `shape.Solids[0]` meanwhile, had recorded no fingerprints. 14 tests. |
| 0.1.0 | 2026-12-02 | Initial release, lifted from the bac-kit-case port and generalized: `finish` (anodize compensation), `settings`, `fingerprint`, `run` and `export` (STEP label, mesh check, 3MF, FCStd) are new; `geom` gains `bore()` and `halfspace()`. First used by the bac-structure rail. |

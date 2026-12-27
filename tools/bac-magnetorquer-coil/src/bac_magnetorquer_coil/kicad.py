# SPDX-License-Identifier: MIT
"""Write a layout as a stand-alone KiCad preview board.

The file is for looking at a candidate in KiCad (3D view, DRC, measuring). It is
not meant to replace a board that is edited by hand.
"""

from __future__ import annotations

import math
import uuid
from pathlib import Path

import numpy as np

from . import __version__
from .geometry import MTQ_A, Layout
from .render import layer_name

FIT_TOL = 0.0005  # mm, vertex distance to a fitted arc
SAG_MAX = 0.003  # mm, a chord may sit this far inside its arc
NAMESPACE = uuid.UUID("6a2f7c1e-5b0d-4d7e-9a53-0c1f6b0e2d11")


def _circle(p1, p2, p3):
    ax, ay = p1
    bx, by = p2
    cx, cy = p3
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return None
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    return ux, uy, math.hypot(ax - ux, ay - uy)


def _arc_ok(pts: np.ndarray, i: int, j: int):
    fit = _circle(pts[i], pts[(i + j) // 2], pts[j])
    if fit is None:
        return None
    cx, cy, r = fit
    if r > 500.0:
        return None
    seg = pts[i : j + 1]
    if np.abs(np.hypot(seg[:, 0] - cx, seg[:, 1] - cy) - r).max() > FIT_TOL:
        return None
    chords = np.hypot(*(seg[1:] - seg[:-1]).T)
    half = chords.max() / 2
    if half >= r or r - math.sqrt(r * r - half * half) > SAG_MAX:
        return None
    ang = np.unwrap(np.arctan2(seg[:, 1] - cy, seg[:, 0] - cx))
    steps = np.diff(ang)
    if not (np.all(steps > 0) or np.all(steps < 0)) or abs(ang[-1] - ang[0]) > 1.9 * math.pi:
        return None
    mid = (ang[0] + ang[-1]) / 2
    return (cx + r * math.cos(mid), cy + r * math.sin(mid))


def fit_primitives(points: np.ndarray) -> list[tuple]:
    """Turn a polyline into ('line', a, b) and ('arc', start, mid, end) pieces."""
    keep = np.ones(len(points), dtype=bool)
    keep[1:] = np.hypot(*(points[1:] - points[:-1]).T) > 1e-7
    pts = points[keep]
    out: list[tuple] = []
    i, n = 0, len(pts)
    while i < n - 1:
        j, mid = i, None
        k = i + 3
        while k < n:
            m = _arc_ok(pts, i, k)
            if m is None:
                break
            j, mid = k, m
            k += 1
        if mid is not None:
            out.append(("arc", tuple(pts[i]), mid, tuple(pts[j])))
            i = j
            continue
        a, b = tuple(pts[i]), tuple(pts[i + 1])
        if out and out[-1][0] == "line":
            p0, p1 = out[-1][1], out[-1][2]
            cross = (p1[0] - p0[0]) * (b[1] - p0[1]) - (p1[1] - p0[1]) * (b[0] - p0[0])
            if abs(cross) < 1e-7 * max(1.0, math.hypot(b[0] - p0[0], b[1] - p0[1])):
                out[-1] = ("line", p0, b)
                i += 1
                continue
        out.append(("line", a, b))
        i += 1
    return out


class _Writer:
    def __init__(self, origin: tuple[float, float]):
        self.ox, self.oy = origin
        self.items: list[str] = []
        self.count = 0

    def xy(self, p) -> str:
        return f"{self.ox + p[0]:.4f} {self.oy - p[1]:.4f}"

    def uid(self) -> str:
        self.count += 1
        return str(uuid.uuid5(NAMESPACE, str(self.count)))

    def track(self, prim: tuple, width: float, layer: str) -> None:
        if prim[0] == "line":
            self.items.append(
                f"\t(segment (start {self.xy(prim[1])}) (end {self.xy(prim[2])}) (width {width:g}) "
                f'(layer "{layer}") (net 1) (uuid "{self.uid()}"))'
            )
        else:
            self.items.append(
                f"\t(arc (start {self.xy(prim[1])}) (mid {self.xy(prim[2])}) (end {self.xy(prim[3])}) "
                f'(width {width:g}) (layer "{layer}") (net 1) (uuid "{self.uid()}"))'
            )

    def graphic(self, prim: tuple, layer: str, width: float = 0.05) -> None:
        stroke = f'(stroke (width {width:g}) (type default)) (layer "{layer}") (uuid "{self.uid()}"))'
        if prim[0] == "line":
            self.items.append(f"\t(gr_line (start {self.xy(prim[1])}) (end {self.xy(prim[2])}) {stroke}")
        elif prim[0] == "arc":
            self.items.append(
                f"\t(gr_arc (start {self.xy(prim[1])}) (mid {self.xy(prim[2])}) (end {self.xy(prim[3])}) {stroke}"
            )
        else:
            (cx, cy), r = prim[1], prim[2]
            unfilled = stroke.replace("(type default))", "(type default)) (fill none)")
            self.items.append(f"\t(gr_circle (center {self.xy((cx, cy))}) (end {self.xy((cx + r, cy))}) {unfilled}")


def copper_layers(count: int) -> list[str]:
    total = max(2, count + count % 2)
    return [layer_name(i, total) for i in range(total)]


def export(lay: Layout, out: str | Path, origin: tuple[float, float] = (210.0, 148.5)) -> Path:
    out = Path(out)
    cfg = lay.cfg
    names = copper_layers(len(lay.paths))
    w = _Writer(origin)

    polys = getattr(lay.material, "geoms", [lay.material])
    for poly in polys:
        for ring in [poly.exterior, *poly.interiors]:
            for prim in fit_primitives(np.asarray(ring.coords)):
                w.graphic(prim, "Edge.Cuts")
    for h in lay.board.holes:
        w.graphic(("circle", (h.x, h.y), h.drill / 2), "Edge.Cuts")
        w.graphic(("circle", (h.x, h.y), h.pad / 2), "Cmts.User", 0.1)
    tab_pad = {t.name: t.pad_diameter for t in cfg.tabs}
    for name, pos in lay.pads.items():
        term = cfg.mtq_a if name == MTQ_A else cfg.mtq_b
        w.graphic(("circle", pos, tab_pad.get(term.tab, 1.5) / 2), "Cmts.User", 0.1)
        w.items.append(
            f'\t(gr_text "{name}" (at {w.xy((pos[0], pos[1] - 1.6))} 0) (layer "Cmts.User") (uuid "{w.uid()}")\n'
            f"\t\t(effects (font (size 0.8 0.8) (thickness 0.12)))\n\t)"
        )
    for k in lay.keepouts:
        for prim in fit_primitives(np.asarray(k.exterior.coords)):
            w.graphic(prim, "Cmts.User", 0.1)

    for i, path in enumerate(lay.paths):
        for prim in fit_primitives(path):
            w.track(prim, cfg.coil.track_width, names[i])
    for v in lay.vias:
        w.items.append(
            f"\t(via (at {w.xy((v.x, v.y))}) (size {cfg.via.diameter:g}) (drill {cfg.via.drill:g}) "
            f'(layers "F.Cu" "B.Cu") (net 1) (uuid "{w.uid()}"))'
        )

    ids = {0: "F.Cu", 31: "B.Cu"}
    for n, name in enumerate(names[1:-1], start=1):
        ids[n] = name
    layer_lines = [f'\t\t({i} "{ids[i]}" signal)' for i in sorted(ids)]
    layer_lines += [
        '\t\t(36 "B.SilkS" user "B.Silkscreen")',
        '\t\t(37 "F.SilkS" user "F.Silkscreen")',
        '\t\t(38 "B.Mask" user)',
        '\t\t(39 "F.Mask" user)',
        '\t\t(41 "Cmts.User" user "User.Comments")',
        '\t\t(44 "Edge.Cuts" user)',
        '\t\t(45 "Margin" user)',
        '\t\t(46 "B.CrtYd" user "B.Courtyard")',
        '\t\t(47 "F.CrtYd" user "F.Courtyard")',
    ]
    c = cfg.coil
    head = [
        "(kicad_pcb",
        "\t(version 20240108)",
        '\t(generator "bac_magnetorquer_coil")',
        f'\t(generator_version "{__version__}")',
        f"\t(general\n\t\t(thickness {lay.board.thickness:g})\n\t\t(legacy_teardrops no)\n\t)",
        '\t(paper "A3")',
        "\t(title_block",
        f'\t\t(title "Magnetorquer coil preview – {lay.board.name}")',
        f'\t\t(comment 1 "{c.layers} layers, {lay.turns_per_layer} turns per layer, '
        f'track {c.track_width:g} mm, spacing {c.track_spacing:g} mm")',
        '\t\t(comment 2 "Generated preview, not a release file")',
        "\t)",
        "\t(layers",
        *layer_lines,
        "\t)",
        "\t(setup\n\t\t(pad_to_mask_clearance 0)\n\t)",
        '\t(net 0 "")',
        '\t(net 1 "MTQ_COIL")',
    ]
    out.write_text("\n".join([*head, *w.items, ")"]) + "\n", encoding="utf-8")
    return out

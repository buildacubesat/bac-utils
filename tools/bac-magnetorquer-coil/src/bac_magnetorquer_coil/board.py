# SPDX-License-Identifier: MIT
"""Board outline: read Edge.Cuts from a KiCad board, or load a stored preset.

Coordinates are mm from the board center, y up, long axis along y
(for the XY panels the Yp edge here is the Zp side, seen from the outside face).
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

ARC_STEP_DEG = 1.0


@dataclass
class Hole:
    x: float
    y: float
    drill: float
    pad: float


@dataclass
class Board:
    name: str
    lines: list[list[float]] = field(default_factory=list)  # x1 y1 x2 y2
    arcs: list[list[float]] = field(default_factory=list)  # start mid end
    circles: list[list[float]] = field(default_factory=list)  # cx cy r
    holes: list[Hole] = field(default_factory=list)
    thickness: float = 1.6

    def __post_init__(self) -> None:
        self.outline, self.apertures = self._polygons()

    def _polygons(self) -> tuple[Polygon, list[Polygon]]:
        strings = [LineString([(s[0], s[1]), (s[2], s[3])]) for s in self.lines]
        strings += [LineString(arc_points(a)) for a in self.arcs]
        rings = [Polygon(p.exterior) for p in polygonize(unary_union(strings))]
        if not rings:
            raise ValueError(f"board '{self.name}': Edge.Cuts has no closed outline")
        rings.sort(key=lambda p: p.area, reverse=True)
        outline = rings[0]
        apertures = [r for r in rings[1:] if outline.contains(r)]
        return outline, apertures

    @property
    def size(self) -> tuple[float, float]:
        x0, y0, x1, y1 = self.outline.bounds
        return x1 - x0, y1 - y0

    def to_json(self) -> str:
        return json.dumps(
            {
                "name": self.name,
                "thickness": self.thickness,
                "lines": self.lines,
                "arcs": self.arcs,
                "circles": self.circles,
                "holes": [[h.x, h.y, h.drill, h.pad] for h in self.holes],
            },
            indent=1,
        )

    @classmethod
    def from_json(cls, text: str) -> Board:
        d = json.loads(text)
        return cls(
            name=d["name"],
            lines=d["lines"],
            arcs=d["arcs"],
            circles=d.get("circles", []),
            holes=[Hole(*h) for h in d.get("holes", [])],
            thickness=d.get("thickness", 1.6),
        )


def arc_center(a: list[float]) -> tuple[float, float, float]:
    """Center and radius of the circle through start, mid, end."""
    x1, y1, x2, y2, x3, y3 = a
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-12:
        raise ValueError("arc points are collinear")
    s1, s2, s3 = x1 * x1 + y1 * y1, x2 * x2 + y2 * y2, x3 * x3 + y3 * y3
    cx = (s1 * (y2 - y3) + s2 * (y3 - y1) + s3 * (y1 - y2)) / d
    cy = (s1 * (x3 - x2) + s2 * (x1 - x3) + s3 * (x2 - x1)) / d
    return cx, cy, math.hypot(x1 - cx, y1 - cy)


def arc_points(a: list[float], step_deg: float = ARC_STEP_DEG) -> list[tuple[float, float]]:
    cx, cy, r = arc_center(a)
    a0 = math.atan2(a[1] - cy, a[0] - cx)
    am = math.atan2(a[3] - cy, a[2] - cx)
    a1 = math.atan2(a[5] - cy, a[4] - cx)
    ccw = (am - a0) % math.tau < (a1 - a0) % math.tau
    sweep = (a1 - a0) % math.tau if ccw else -((a0 - a1) % math.tau)
    n = max(2, math.ceil(abs(math.degrees(sweep)) / step_deg))
    pts = [(cx + r * math.cos(a0 + sweep * i / n), cy + r * math.sin(a0 + sweep * i / n)) for i in range(n + 1)]
    pts[0], pts[-1] = (a[0], a[1]), (a[4], a[5])
    return pts


_NUM = r"(-?[\d.]+(?:e-?\d+)?)"


def _block_end(text: str, start: int) -> int:
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i + 1
    raise ValueError("unbalanced s-expression")


def _blocks(text: str, token: str):
    for m in re.finditer(r"\(" + re.escape(token) + r"[\s)]", text):
        yield text[m.start() : _block_end(text, m.start())]


def _pt(block: str, key: str) -> tuple[float, float] | None:
    m = re.search(r"\(" + key + r"\s+" + _NUM + r"\s+" + _NUM, block)
    return (float(m.group(1)), float(m.group(2))) if m else None


def import_kicad(path: Path, name: str | None = None) -> Board:
    """Read Edge.Cuts graphics and mounting holes from a .kicad_pcb file."""
    text = Path(path).read_text(encoding="utf-8")
    raw_lines, raw_arcs, raw_circles = [], [], []
    for kind in ("gr_line", "gr_arc", "gr_circle", "gr_rect"):
        for b in _blocks(text, kind):
            if '(layer "Edge.Cuts")' not in b:
                continue
            s, e = _pt(b, "start"), _pt(b, "end")
            if kind == "gr_line" and s != e:
                raw_lines.append([*s, *e])
            elif kind == "gr_arc":
                raw_arcs.append([*s, *_pt(b, "mid"), *e])
            elif kind == "gr_circle":
                c = _pt(b, "center")
                raw_circles.append([*c, math.hypot(e[0] - c[0], e[1] - c[1])])
            elif kind == "gr_rect":
                (x0, y0), (x1, y1) = s, e
                raw_lines += [[x0, y0, x1, y0], [x1, y0, x1, y1], [x1, y1, x0, y1], [x0, y1, x0, y0]]
    raw_holes = []
    for b in _blocks(text, "footprint"):
        if "MountingHole" not in b[:200]:
            continue
        at = _pt(b, "at")
        drill = max((float(v) for v in re.findall(r"\(drill\s+" + _NUM, b)), default=0.0)
        pad = max((float(v) for v in re.findall(r"\(size\s+" + _NUM, b)), default=drill)
        raw_holes.append([*at, drill, pad])
    if not raw_lines and not raw_arcs:
        raise ValueError(f"{path}: no Edge.Cuts lines or arcs found")

    xs = [v for s in raw_lines for v in (s[0], s[2])] + [v for a in raw_arcs for v in a[0::2]]
    ys = [v for s in raw_lines for v in (s[1], s[3])] + [v for a in raw_arcs for v in a[1::2]]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    rotate = (max(xs) - min(xs)) > (max(ys) - min(ys))

    def tf(x: float, y: float) -> tuple[float, float]:
        x, y = x - cx, -(y - cy)  # KiCad y points down
        if rotate:
            x, y = -y, x
        return round(x, 6) + 0.0, round(y, 6) + 0.0

    m = re.search(r"\(general[\s\S]*?\(thickness\s+" + _NUM, text)
    title = re.search(r'\(title "([^"]*)"', text)
    return Board(
        name=name or (title.group(1) if title else Path(path).stem),
        lines=[[*tf(s[0], s[1]), *tf(s[2], s[3])] for s in raw_lines],
        arcs=[[*tf(a[0], a[1]), *tf(a[2], a[3]), *tf(a[4], a[5])] for a in raw_arcs],
        circles=[[*tf(c[0], c[1]), c[2]] for c in raw_circles],
        holes=[Hole(*tf(h[0], h[1]), h[2], h[3]) for h in raw_holes],
        thickness=float(m.group(1)) if m else 1.6,
    )


def presets() -> list[str]:
    folder = resources.files(__package__).joinpath("boards")
    return sorted(p.name[:-5] for p in folder.iterdir() if p.name.endswith(".json"))


def load_board(preset: str | None = None, file: str | Path | None = None) -> Board:
    if file:
        path = Path(file)
        if path.suffix == ".kicad_pcb":
            return import_kicad(path)
        return Board.from_json(path.read_text(encoding="utf-8"))
    name = preset or "magnetorquer-xy-2u-v1r2"
    try:
        text = resources.files(__package__).joinpath("boards", f"{name}.json").read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ValueError(f"unknown board preset '{name}' – available: {', '.join(presets())}") from None
    return Board.from_json(text)

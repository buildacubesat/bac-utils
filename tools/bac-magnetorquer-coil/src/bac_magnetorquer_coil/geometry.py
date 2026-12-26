# SPDX-License-Identifier: MIT
"""Coil geometry: concentric turns around the mounting holes, one spiral per layer.

Turns are offset curves of the board edge (pack = "outer") or of the aperture
(pack = "inner"). A mounting hole or keepout is passed on the free side until a
turn would touch it; from there on the turns bend around it.

Every layer uses each turn from its seam to one jog length before the seam, then
steps to the next turn. The seam moves back by one jog length per layer, so the
end of a layer and the start of the next sit on the same spot of the same turn –
that is where the via goes, pushed out into the margin.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import substring, unary_union

from .board import Board, load_board
from .config import Config, Terminal

QUAD = 32  # segments per quarter circle in offset curves
GUARD = 0.002  # mm added to every clearance, absorbs rounding in the offset curves
TIDY = 0.0003  # mm, vertex reduction after each offset step
MTQ_A, MTQ_B = "MTQ_A", "MTQ_B"  # the two ends of the coil


@dataclass
class ViaPos:
    x: float
    y: float
    layer_a: int
    layer_b: int
    side: str  # "inner" or "outer" margin


@dataclass
class Layout:
    cfg: Config
    board: Board
    material: Polygon  # board with apertures and tabs
    tabs: dict[str, Polygon] = field(default_factory=dict)
    rings: list[np.ndarray] = field(default_factory=list)  # inner to outer, closed
    paths: list[np.ndarray] = field(default_factory=list)  # per layer, MTQ_A to MTQ_B
    vias: list[ViaPos] = field(default_factory=list)
    pads: dict[str, tuple[float, float]] = field(default_factory=dict)
    feeds: dict[str, tuple[float, float]] = field(default_factory=dict)
    keepouts: list[Polygon] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stop_reason: str = ""

    @property
    def turns_per_layer(self) -> int:
        return len(self.rings)


def _largest(geom) -> Polygon | None:
    if geom is None or geom.is_empty:
        return None
    if isinstance(geom, MultiPolygon):
        geom = max(geom.geoms, key=lambda g: g.area)
    return geom if isinstance(geom, Polygon) else None


def _keepout_shapes(cfg: Config) -> list[Polygon]:
    shapes = []
    for k in cfg.keepouts:
        if k.shape == "circle":
            shapes.append(Point(k.x, k.y).buffer(k.d / 2, quad_segs=QUAD))
        elif k.shape == "rect":
            shapes.append(box(k.x - k.w / 2, k.y - k.h / 2, k.x + k.w / 2, k.y + k.h / 2))
        else:
            raise ValueError(f"keepout shape '{k.shape}' must be 'circle' or 'rect'")
    return shapes


def _disc(x: float, y: float, radius: float) -> Polygon:
    """Polygon that fully contains the circle (vertices pushed out by the chord sag)."""
    return Point(x, y).buffer(radius / math.cos(math.pi / (4 * QUAD)), quad_segs=QUAD)


def _obstacles(board: Board, cfg: Config) -> list[Polygon]:
    """Areas the track centerline has to stay out of."""
    c = cfg.coil
    half = c.track_width / 2 + GUARD
    obst = [_disc(h.x, h.y, max(h.pad, h.drill) / 2 + c.hole_clearance + half) for h in board.holes]
    for k in cfg.keepouts:
        grow = c.keepout_clearance + half
        if k.shape == "circle":
            obst.append(_disc(k.x, k.y, k.d / 2 + grow))
        else:
            obst.append(box(k.x - k.w / 2, k.y - k.h / 2, k.x + k.w / 2, k.y + k.h / 2).buffer(grow, quad_segs=QUAD))
    return obst


def _filled(geom) -> Polygon | None:
    poly = _largest(geom)
    return Polygon(poly.exterior) if poly is not None else None


def _next_outer(region: Polygon, obst: list[Polygon], alive: set[int], rc: float) -> Polygon | None:
    """Round the convex corners of the region; bend around obstacles the edge would touch."""
    while True:
        shape = _largest(region.buffer(-rc, quad_segs=QUAD).buffer(rc, quad_segs=QUAD))
        if shape is None:
            return None
        shape = _largest(shape.intersection(region))  # the buffer may overshoot by microns
        if shape is None:
            return None
        hit = [i for i in sorted(alive) if shape.exterior.intersects(obst[i])]
        if not hit:
            break
        for i in hit:
            region = region.difference(obst[i])
            alive.discard(i)
        region = _largest(region)
        if region is None:
            return None
    for i in [i for i in alive if not shape.intersects(obst[i])]:
        alive.discard(i)
    return _largest(shape.simplify(TIDY))


def _next_inner(region: Polygon, obst: list[Polygon], alive: set[int], rc: float) -> Polygon:
    while True:
        shape = _filled(region.buffer(rc, quad_segs=QUAD).buffer(-rc, quad_segs=QUAD))
        shape = _filled(shape.union(region))
        hit = [i for i in sorted(alive) if shape.exterior.intersects(obst[i])]
        if not hit:
            break
        for i in hit:
            region = _filled(region.union(obst[i]))
            alive.discard(i)
    for i in [i for i in alive if shape.contains(obst[i])]:
        alive.discard(i)
    return _filled(shape.simplify(TIDY))


def build_rings(board: Board, cfg: Config) -> tuple[list[np.ndarray], str]:
    """Closed turn centerlines, innermost first.

    Each turn is built from the previous one, so the spacing between neighbors
    holds even where the offset library rounds by a few microns.
    """
    c = cfg.coil
    pitch = c.track_width + c.track_spacing + GUARD
    half = c.track_width / 2 + GUARD
    rc = c.corner_radius
    obst = _obstacles(board, cfg)
    alive = set(range(len(obst)))
    outer_limit = _largest(board.outline.buffer(-(c.margin_outer + half), quad_segs=QUAD))
    inner_keep = None
    if board.apertures:
        inner_keep = unary_union(board.apertures).buffer(c.margin_inner + half, quad_segs=QUAD)
    if outer_limit is None:
        return [], "the outer margin leaves no room"
    if c.pack == "inner" and inner_keep is None:
        raise ValueError("coil.pack = 'inner' needs a board with an aperture")

    rings: list = []
    reason = ""
    shape: Polygon | None = None
    while True:
        if c.max_turns and len(rings) >= c.max_turns:
            reason = "max_turns reached"
            break
        if c.pack == "outer":
            region = outer_limit if shape is None else _largest(shape.buffer(-pitch, quad_segs=QUAD))
            shape = _next_outer(region, obst, alive, rc) if region is not None else None
            if shape is None:
                reason = "no room left toward the center"
                break
            if inner_keep is not None and not shape.contains(inner_keep):
                reason = "inner margin reached"
                break
            if inner_keep is None and shape.buffer(-(rc + pitch)).is_empty:
                reason = "center reached"
                break
        else:
            region = _filled(inner_keep if shape is None else shape.buffer(pitch, quad_segs=QUAD))
            shape = _next_inner(region, obst, alive, rc)
            if not outer_limit.contains(shape):
                reason = "outer margin reached"
                break
        rings.append(shape.exterior)

    if c.pack == "outer":
        rings.reverse()
    out = []
    ccw = c.direction == "ccw"
    for r in rings:
        pts = np.asarray(r.coords)
        if r.is_ccw != ccw:
            pts = pts[::-1]
        out.append(np.ascontiguousarray(pts))
    return out, reason


def _material(
    board: Board, cfg: Config
) -> tuple[Polygon, dict[str, Polygon], dict[str, tuple[float, float]], list[str]]:
    """Board area with tabs added, the tab shapes and their pad centers."""
    warnings: list[str] = []
    tabs: dict[str, Polygon] = {}
    pads: dict[str, tuple[float, float]] = {}
    if not board.apertures:
        if cfg.tabs:
            warnings.append("board has no aperture – tabs ignored")
        return board.outline, tabs, pads, warnings
    aperture = unary_union(board.apertures)
    ax0, _, ax1, _ = max(board.apertures, key=lambda a: a.area).bounds
    for t in cfg.tabs:
        if t.edge == "x-":
            shape = box(ax0 - 0.5, t.along - t.width / 2, ax0 + t.depth, t.along + t.width / 2)
            pads[t.name] = (ax0 + t.pad_inset, t.along)
        else:
            shape = box(ax1 - t.depth, t.along - t.width / 2, ax1 + 0.5, t.along + t.width / 2)
            pads[t.name] = (ax1 - t.pad_inset, t.along)
        tabs[t.name] = shape.intersection(aperture)
        aperture = aperture.difference(shape)
        if t.pad_inset + t.pad_diameter / 2 > t.depth:
            warnings.append(f"tab '{t.name}': pad reaches past the tab tip")
    return board.outline.difference(aperture), tabs, pads, warnings


def _terminal_point(term: Terminal, pads: dict[str, tuple[float, float]]) -> tuple[float, float] | None:
    if term.x is not None and term.y is not None:
        return (term.x, term.y)
    if term.tab and term.tab in pads:
        x, y = pads[term.tab]
        return (x, y + term.offset)
    return None


def _sub(ring: LineString, start: float, length: float) -> np.ndarray:
    """Points along a closed ring from param start, forward by length."""
    total = ring.length
    start %= total
    if start + length <= total:
        return np.asarray(substring(ring, start, start + length).coords)
    a = np.asarray(substring(ring, start, total).coords)
    b = np.asarray(substring(ring, 0.0, start + length - total).coords)
    return np.vstack([a, b[1:]])


def _normal(ring: LineString, param: float, inward: bool) -> np.ndarray:
    total = ring.length
    a = np.asarray(ring.interpolate((param - 0.01) % total).coords[0])
    b = np.asarray(ring.interpolate((param + 0.01) % total).coords[0])
    t = (b - a) / np.linalg.norm(b - a)
    n = np.array([-t[1], t[0]])
    p = np.asarray(ring.interpolate(param % total).coords[0])
    inside = Polygon(ring).contains(Point(*(p + 0.05 * n)))
    return n if inside == inward else -n


def _is_straight(ring: LineString, start: float, length: float) -> bool:
    pts = _sub(ring, start, length)
    chord = pts[-1] - pts[0]
    norm = np.linalg.norm(chord)
    if norm < 1e-9:
        return False
    rel, unit = pts - pts[0], chord / norm
    d = np.abs(rel[:, 0] * unit[1] - rel[:, 1] * unit[0])
    return bool(d.max() < 1e-3)


def build_layout(cfg: Config, board: Board | None = None) -> Layout:
    board = board or load_board(cfg.board.preset, cfg.board.file or None)
    if cfg.board.thickness:
        board.thickness = cfg.board.thickness
    c = cfg.coil
    w, s = c.track_width, c.track_spacing
    pitch = w + s + GUARD
    jog = c.jog_length
    n = c.layers
    # Each jog starts a little earlier than the one inside it, so the slanted
    # pieces keep the full spacing: skew = jog - hypot(jog, pitch) < 0.
    skew = jog - math.hypot(jog, pitch)

    material, tabs, pads, warnings = _material(board, cfg)
    lay = Layout(cfg=cfg, board=board, material=material, tabs=tabs, warnings=warnings)
    lay.keepouts = _keepout_shapes(cfg)
    lay.rings, lay.stop_reason = build_rings(board, cfg)
    if not lay.rings:
        lay.warnings.append(f"no turn fits ({lay.stop_reason})")
        return lay

    if w < cfg.fab.min_track:
        lay.warnings.append(f"track width {w:g} mm is below fab.min_track {cfg.fab.min_track:g} mm")
    if s < cfg.fab.min_space:
        lay.warnings.append(f"track spacing {s:g} mm is below fab.min_space {cfg.fab.min_space:g} mm")

    lines = [LineString(r) for r in lay.rings]
    order = lines if c.start_side == "inner" else lines[::-1]
    start_ring, far_ring = order[0], order[-1]
    if min(ring.length for ring in lines) < (n + 2) * (jog - len(lines) * skew):
        lay.warnings.append("turns are too short for coil.jog_length times the layer count")
        return lay

    pad_a = _terminal_point(cfg.mtq_a, pads)
    pad_b = _terminal_point(cfg.mtq_b, pads)
    if pad_a is None:
        x0, y0, x1, y1 = start_ring.bounds
        seam_ref = Point(x0, (y0 + y1) / 2)
    else:
        seam_ref = Point(*pad_a)
    seams = {id(ring): ring.project(seam_ref) for ring in lines}
    shift = jog - len(lines) * skew  # seam step per layer

    span = n * shift  # vias, jogs and the natural end of the winding sit in this stretch
    for label, ring in (("innermost", lines[0]), ("outermost", lines[-1])):
        if not _is_straight(ring, seams[id(ring)] - span, span + pitch):
            lay.warnings.append(
                f"the {label} turn bends within {span:.1f} mm before the MTQ_A point – "
                "vias and jogs need a straight run there, move the MTQ_A terminal"
            )

    b_on_start_side = n % 2 == 0
    b_len = None
    if pad_b is not None and b_on_start_side:
        s_last = seams[id(start_ring)] - (n - 1) * shift + (len(lines) - 1) * skew
        b_len = (start_ring.project(Point(*pad_b)) - s_last) % start_ring.length
        if b_len > start_ring.length - jog:
            b_len = start_ring.length - jog
            lay.warnings.append("the MTQ_B pad sits in the jog zone – the winding ends one jog length earlier")
    elif pad_b is not None:
        lay.warnings.append(
            f"{n} layers is odd: the winding ends on the {'outer' if c.start_side == 'inner' else 'inner'} "
            "edge, away from the MTQ_B pad – it needs a bridge across the turns"
        )

    d_off = w / 2 + s + cfg.via.diameter / 2
    count = len(order)
    paths: list[np.ndarray] = []
    for layer in range(n):
        seq = order if layer % 2 == 0 else order[::-1]
        pieces = []
        for idx, ring in enumerate(seq):
            start = seams[id(ring)] - layer * shift + idx * skew
            length = ring.length - jog + skew
            if layer == n - 1 and idx == count - 1 and b_len is not None:
                length = b_len
            pieces.append(_sub(ring, start, length))
        paths.append(np.vstack(pieces))

    for layer in range(n - 1):
        far = layer % 2 == 0
        ring = far_ring if far else start_ring
        inward = (c.start_side == "outer") if far else (c.start_side == "inner")
        param = seams[id(ring)] - (layer + 1) * shift
        center = paths[layer][-1] + d_off * _normal(ring, param, inward)
        lay.vias.append(ViaPos(float(center[0]), float(center[1]), layer, layer + 1, "inner" if inward else "outer"))
        paths[layer] = np.vstack([paths[layer], center])
        paths[layer + 1] = np.vstack([center, paths[layer + 1]])

    lay.feeds[MTQ_A] = (float(paths[0][0][0]), float(paths[0][0][1]))
    lay.feeds[MTQ_B] = (float(paths[-1][-1][0]), float(paths[-1][-1][1]))
    if pad_a is not None:
        lay.pads[MTQ_A] = pad_a
        paths[0] = np.vstack([np.asarray(pad_a), paths[0]])
    if pad_b is not None and b_on_start_side:
        lay.pads[MTQ_B] = pad_b
        paths[-1] = np.vstack([paths[-1], np.asarray(pad_b)])
    lay.paths = paths
    _check_vias_and_leads(lay)
    return lay


def _check_vias_and_leads(lay: Layout) -> None:
    cfg = lay.cfg
    w, s = cfg.coil.track_width, cfg.coil.track_spacing
    dia = cfg.via.diameter
    allowed = lay.material.buffer(-(cfg.fab.edge_clearance + dia / 2))
    for side in ("outer", "inner"):
        bad = [v for v in lay.vias if v.side == side and not allowed.contains(Point(v.x, v.y))]
        if bad:
            need = s + dia + cfg.fab.edge_clearance
            lay.warnings.append(
                f"{len(bad)} via(s) in the {side} margin are closer than {cfg.fab.edge_clearance:g} mm to the "
                f"board edge – coil.margin_{side} needs about {need:.2f} mm"
            )
    for h in lay.board.holes:
        for v in lay.vias:
            if math.hypot(v.x - h.x, v.y - h.y) < h.pad / 2 + dia / 2 + cfg.coil.hole_clearance:
                lay.warnings.append("a via sits on a mounting hole pad – move the MTQ_A terminal")
                break
    leads = []
    if MTQ_A in lay.pads:
        leads.append((MTQ_A, LineString([lay.pads[MTQ_A], lay.feeds[MTQ_A]])))
    if MTQ_B in lay.pads:
        leads.append((MTQ_B, LineString([lay.feeds[MTQ_B], lay.pads[MTQ_B]])))
    for name, lead in leads:
        if not lay.material.buffer(1e-6).contains(lead):
            lay.warnings.append(f"the {name} lead leaves the board – check the tab position")
        for v in lay.vias:
            if lead.distance(Point(v.x, v.y)) < dia / 2 + w / 2 + s - 1e-6:
                lay.warnings.append(f"the {name} lead passes too close to a via – shift the pad along the tab")
                break


def clearances(lay: Layout) -> dict[str, float]:
    """Smallest copper gaps found in the finished geometry, mm."""
    cfg = lay.cfg
    w = cfg.coil.track_width
    lines = [LineString(r) for r in lay.rings]
    out: dict[str, float] = {}
    if len(lines) > 1:
        out["turn_to_turn"] = min(a.distance(b) for a, b in zip(lines, lines[1:], strict=False)) - w
    if lines:
        out["to_board_edge"] = lines[-1].distance(lay.board.outline.exterior) - w / 2
        if lay.board.apertures:
            out["to_aperture"] = min(lines[0].distance(a.exterior) for a in lay.board.apertures) - w / 2
        if lay.board.holes:
            out["to_hole_pad"] = (
                min(ring.distance(Point(h.x, h.y)) - h.pad / 2 for ring in lines for h in lay.board.holes) - w / 2
            )
        if lay.keepouts:
            out["to_keepout"] = min(ring.distance(k) for ring in lines for k in lay.keepouts) - w / 2
    return out

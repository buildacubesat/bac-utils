# SPDX-License-Identifier: MIT
"""Shape helpers for FreeCAD models (run inside FreeCAD: ``import Part``).

Lifted from bac-kit-case v1.0.1 (``s_enclosure/geom.py``), reduced to what is not specific to the case.
2D helpers take points in a sketch plane: ``plane`` = "XY", "XZ" or "YZ", ``z`` = position along its normal.
"""

from __future__ import annotations

import math
import os
import tempfile

import Part
from FreeCAD import Vector as V

from . import chain

__all__ = [
    "BuildError",
    "solid",
    "fillet",
    "chamfer",
    "unmeshed",
    "healed",
    "seg",
    "arc3",
    "poly",
    "rrect",
    "face",
    "chain_wire",
    "chain_prism",
    "chain_edges",
    "ruled",
    "ruled_stack",
    "bore",
    "halfspace",
    "add",
    "hide",
]


class BuildError(RuntimeError):
    """A part did not come out as one valid solid, or a modeling step failed."""


def solid(shape, name, solids=1):
    """Return ``shape`` if it is valid and has the expected number of solids, otherwise stop the build."""
    if shape is None or shape.isNull():
        raise BuildError(f"{name}: empty shape")
    if not shape.isValid():
        raise BuildError(f"{name}: invalid shape")
    if len(shape.Solids) != solids:
        raise BuildError(f"{name}: expected {solids} solid(s), got {len(shape.Solids)}")
    return shape


def unmeshed(shape, defl=0.05):
    """indices of faces that give no triangles (the STL would have a hole there)"""
    return [i for i, f in enumerate(shape.Faces) if f.Area > 1e-6 and not f.tessellate(defl)[1]]


def fillet(shape, r, edges, name):
    """Fillet that retries with the radius nudged by microns when a face comes out that does not mesh."""
    if not edges:
        raise BuildError(f"{name}: no edges selected for the R{r:g} fillet")
    out, err = None, None
    for dr in (0.0, 0.001, -0.001, 0.003, -0.003, 0.01):
        try:
            cand = shape.makeFillet(r + dr, edges)
        except Exception as ex:  # OpenCascade raises plain Part.OCCError and friends
            err = ex
            continue
        if not unmeshed(cand):
            out = cand
            break
        err = "a face does not mesh"
    if out is None:
        raise BuildError(f"{name}: R{r:g} fillet failed ({err})")
    return solid(out, name + " fillet")


def chamfer(shape, d, edges, name):
    if not edges:
        raise BuildError(f"{name}: no edges selected for the {d:g} mm chamfer")
    try:
        out = shape.makeChamfer(d, edges)
    except Exception as ex:
        raise BuildError(f"{name}: {d:g} mm chamfer failed ({ex})") from ex
    return solid(out, name + " chamfer")


def healed(shape):
    """STEP round trip: rebuilds edge curves and tolerances after fillets over fillets or lofts."""
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "s.step")
        shape.exportStep(f)
        return Part.read(f)


# ---------------- 2D sketch helpers ----------------
def _v(p, z, plane):
    if plane == "XY":
        return V(p[0], p[1], z)
    if plane == "XZ":
        return V(p[0], z, p[1])
    return V(z, p[0], p[1])  # "YZ"


def arc3(c, r, a0, a1, z=0.0, plane="XY"):
    """arc around c from angle a0 to a1 (radians)"""
    am = (a0 + a1) / 2

    def pt(a):
        return (c[0] + r * math.cos(a), c[1] + r * math.sin(a))

    return Part.Arc(*[_v(p, z, plane) for p in (pt(a0), pt(am), pt(a1))]).toShape()


def seg(a, b, z=0.0, plane="XY"):
    return Part.LineSegment(_v(a, z, plane), _v(b, z, plane)).toShape()


def face(edges):
    return Part.Face(Part.Wire(Part.__sortEdges__(edges)))


def rrect(x0, x1, y0, y1, r, z=0.0, plane="XY"):
    """rounded rectangle wire"""
    hp = math.pi / 2
    e = [
        seg((x0 + r, y0), (x1 - r, y0), z, plane),
        arc3((x1 - r, y0 + r), r, -hp, 0, z, plane),
        seg((x1, y0 + r), (x1, y1 - r), z, plane),
        arc3((x1 - r, y1 - r), r, 0, hp, z, plane),
        seg((x1 - r, y1), (x0 + r, y1), z, plane),
        arc3((x0 + r, y1 - r), r, hp, 2 * hp, z, plane),
        seg((x0, y1 - r), (x0, y0 + r), z, plane),
        arc3((x0 + r, y0 + r), r, 2 * hp, 3 * hp, z, plane),
    ]
    return Part.Wire(Part.__sortEdges__(e))


def poly(pts, z=0.0, plane="XY"):
    P = [_v(p, z, plane) for p in pts]
    return Part.makePolygon(P + [P[0]])


def chain_wire(corners, radii, z=0.0, plane="XY", closed=True):
    """filleted polyline (see chain.py) -> wire of lines and arcs"""
    es = []
    for s in chain.segments(corners, radii, closed):
        if s[0] == "L":
            es.append(seg(s[1], s[2], z, plane))
        else:
            es.append(Part.Arc(*[_v(q, z, plane) for q in s[1:4]]).toShape())
    return Part.Wire(es)


def chain_prism(corners, radii, z0, z1, plane="XY"):
    """closed filleted polyline in ``plane`` at position z0, extruded along the plane normal to z1"""
    w = chain_wire(corners, radii, z0, plane)
    d = {"XY": V(0, 0, 1), "XZ": V(0, 1, 0), "YZ": V(1, 0, 0)}[plane]
    return Part.Face(w).extrude(d * (z1 - z0))


def chain_edges(corners, radii, P):
    """open filleted polyline -> list of edges; P(a, b) -> Vector"""
    es = []
    for s in chain.segments(corners, radii, False):
        if s[0] == "L":
            es.append(Part.LineSegment(P(*s[1]), P(*s[2])).toShape())
        else:
            es.append(Part.Arc(*[P(*q) for q in s[1:4]]).toShape())
    return es


def ruled(w0, w1):
    """ruled solid between two wires with matching edges: planar quads where both edges are lines, cones where
    they are concentric arcs (a loft would make bilinear B-splines)"""
    v0, v1 = w0.OrderedVertexes, w1.OrderedVertexes
    e0, e1 = w0.OrderedEdges, w1.OrderedEdges
    if len(e0) != len(e1):  # no edge-to-edge match: plain ruled loft
        return Part.makeLoft([w0, w1], True, True)
    faces = [Part.Face(w0), Part.Face(w1)]
    for i, (a, b) in enumerate(zip(e0, e1, strict=True)):
        p0, p1 = v0[i].Point, v0[(i + 1) % len(v0)].Point
        q0, q1 = v1[i].Point, v1[(i + 1) % len(v1)].Point
        nrm = (p1 - p0).cross(q1 - p0)
        flat = nrm.Length > 1e-9 and abs((q0 - p0).dot(nrm)) / nrm.Length < 1e-7
        if isinstance(a.Curve, Part.Line) and isinstance(b.Curve, Part.Line) and flat:
            faces.append(Part.Face(Part.makePolygon([p0, p1, q1, q0, p0])))
        else:
            faces.append(Part.makeLoft([Part.Wire([a]), Part.Wire([b])], False, True).Faces[0])
    sh = Part.Shell(faces)
    sh.sewShape()
    so = Part.Solid(Part.Shell(sh.Faces) if sh.ShapeType != "Shell" else sh)
    if so.Volume < 0:
        so.reverse()
    return so


def ruled_stack(wires):
    """ruled solid through several wires with matching edges (piecewise: planes, cylinders, cones)"""
    parts = [ruled(a, b) for a, b in zip(wires[:-1], wires[1:], strict=True)]
    return parts[0].fuse(parts[1:]).removeSplitter() if len(parts) > 1 else parts[0]


# ---------------- 3D primitives ----------------
def bore(origin, direction, r, t0, t1):
    """cylinder of radius r along ``direction`` (normalized here) from origin + t0*d to origin + t1*d"""
    d = V(direction)
    d.normalize()
    return Part.makeCylinder(r, t1 - t0, V(origin) + d * t0, d)


def halfspace(point, normal, size=1000.0):
    """large box filling the side of the plane through ``point`` that ``normal`` points to (for planar cuts)"""
    n = V(normal)
    n.normalize()
    f = Part.makePlane(2 * size, 2 * size, V(0, 0, 0), n)
    f.translate(V(point) - f.CenterOfMass)
    return f.extrude(n * size)


# ---------------- documents ----------------
def add(doc, name, shape_or_type, **props):
    """Add a feature to a FreeCAD document: a Part type name (e.g. 'Part::Box') or a finished shape."""
    if isinstance(shape_or_type, str):
        o = doc.addObject(shape_or_type, name)
    else:
        o = doc.addObject("Part::Feature", name)
        o.Shape = shape_or_type
    for k, v in props.items():
        setattr(o, k, v)
    return o


def hide(*objs):
    for o in objs:
        if hasattr(o, "Visibility"):
            o.Visibility = False

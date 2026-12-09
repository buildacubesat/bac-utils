# SPDX-License-Identifier: MIT
"""Geometry fingerprints: a few numbers per part that change whenever its geometry changes.

A release stores the fingerprint of every released variant. A later build that differs from it means the
geometry changed, and the part needs at least a patch version bump. :func:`measure` reads a FreeCAD
shape but imports nothing from FreeCAD; :func:`compare` and the JSON helpers are pure Python.
"""

from __future__ import annotations

import json
from pathlib import Path

__all__ = ["center_of_mass", "measure", "compare", "load", "dump"]

# Tolerances: STEP round trips and OpenCascade versions move values in the last digits only.
TOL_LENGTH = 1e-3  # mm, bounding box and center of mass: a STEP round trip moves a box by ~1e-4
TOL_REL = 1e-6  # relative, volume and area


def center_of_mass(shape) -> tuple[float, float, float]:
    """volume-weighted center of the shape's solids, the bounding-box center without solids

    A ``Part.Compound`` has no ``CenterOfMass`` of its own in FreeCAD 1.1, and most built or imported parts
    are compounds holding one solid; for a single solid this equals its ``CenterOfMass``.
    """
    solids = shape.Solids
    if len(solids) == 1:
        c = solids[0].CenterOfMass
        return (c.x, c.y, c.z)
    total = sum(abs(s.Volume) for s in solids)  # an inside-out solid has a negative volume, a true center
    if total <= 0:
        c = shape.BoundBox.Center
        return (c.x, c.y, c.z)
    x, y, z = (sum(getattr(s.CenterOfMass, axis) * abs(s.Volume) for s in solids) / total for axis in "xyz")
    return (x, y, z)


def measure(shape) -> dict:
    """fingerprint of a FreeCAD Part shape"""
    bb = shape.BoundBox
    com = center_of_mass(shape)
    faces: dict[str, int] = {}
    for f in shape.Faces:
        kind = type(f.Surface).__name__
        faces[kind] = faces.get(kind, 0) + 1
    return {
        "solids": len(shape.Solids),
        "volume": round(shape.Volume, 4),
        "area": round(shape.Area, 4),
        "bbox": [round(v, 5) for v in (bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax)],
        "center_of_mass": [round(v, 5) for v in com],
        "faces": dict(sorted(faces.items())),
    }


def compare(old: dict, new: dict) -> list[str]:
    """differences between two fingerprints, empty when they match"""
    out = []
    for key in ("solids", "faces"):
        if old.get(key) != new.get(key):
            out.append(f"{key}: {old.get(key)} -> {new.get(key)}")
    for key in ("volume", "area"):
        a, b = old.get(key, 0.0), new.get(key, 0.0)
        if abs(a - b) > TOL_REL * max(abs(a), abs(b), 1.0):
            out.append(f"{key}: {a:.4f} -> {b:.4f}")
    for key in ("bbox", "center_of_mass"):
        a, b = old.get(key, []), new.get(key, [])
        if len(a) != len(b) or any(abs(x - y) > TOL_LENGTH for x, y in zip(a, b, strict=False)):
            out.append(f"{key}: {a} -> {b}")
    return out


def load(path) -> dict:
    """{variant name: fingerprint} from a JSON file, empty if it does not exist"""
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def dump(path, prints: dict) -> None:
    Path(path).write_text(json.dumps(prints, indent=2, sort_keys=True) + "\n", encoding="utf-8")

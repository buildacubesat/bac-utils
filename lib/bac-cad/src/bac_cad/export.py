# SPDX-License-Identifier: MIT
"""Export finished shapes: STEP with a product name, STL and 3MF meshes checked for holes, FreeCAD projects."""

from __future__ import annotations

import os

import FreeCAD as App

from .geom import BuildError, healed

__all__ = ["step", "mesh", "stl", "threemf", "open_edges", "document"]

# Mesh settings for STL/3MF: fine enough for printing, small enough to share.
LINEAR_DEFLECTION = 0.02  # mm
ANGULAR_DEFLECTION = 0.1  # rad


def step(shape, path, label):
    """STEP file whose product is named ``label`` (Part.exportStep would name it after the translator)"""
    import Import

    doc = App.newDocument("bac_cad_step")
    try:
        obj = doc.addObject("Part::Feature", "Part")
        obj.Label = label
        obj.Shape = shape
        doc.recompute()
        Import.export([obj], path)
    finally:
        App.closeDocument(doc.Name)
    return path


def open_edges(m):
    """mesh edges with only one facet: holes or cracks (edges shared by four facets, where two surfaces touch
    along a line, are harmless and not counted)"""
    import numpy as np

    f = np.array(m.Topology[1], dtype=np.int64)
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    _, c = np.unique(e[:, 0] * (len(m.Topology[0]) + 1) + e[:, 1], return_counts=True)
    return int((c == 1).sum())


def mesh(shape, name="part"):
    """closed triangle mesh of ``shape``; retries on the healed solid, raises if it still has holes"""
    import MeshPart

    def tess(sh):
        return MeshPart.meshFromShape(
            Shape=sh, LinearDeflection=LINEAR_DEFLECTION, AngularDeflection=ANGULAR_DEFLECTION
        )

    m = tess(shape)
    if open_edges(m):
        m = tess(healed(shape))
    n = open_edges(m)
    if n:
        raise BuildError(f"{name}: the mesh is not closed ({n} open edges)")
    return m


def stl(shape, path):
    mesh(shape, os.path.basename(path)).write(path)
    return path


def threemf(shape, path):
    mesh(shape, os.path.basename(path)).write(path)
    return path


def document(path, shapes):
    """FreeCAD project with one feature per (name, shape)"""
    doc = App.newDocument(os.path.splitext(os.path.basename(path))[0].replace("-", "_").replace(".", "_"))
    try:
        for name, sh in shapes:
            obj = doc.addObject("Part::Feature", name.replace("-", "_").replace(".", "_"))
            obj.Label = name
            obj.Shape = sh
        doc.recompute()
        doc.saveAs(path)
    finally:
        App.closeDocument(doc.Name)
    return path

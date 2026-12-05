# SPDX-License-Identifier: MIT
"""A loaded model to the finished preview image: render, frame, gizmo.

The one function the CLI and other tools share (``bac-kicad-generate-artifacts`` renders
its boards through it), so a preview looks the same wherever it is made.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from PIL import Image

from .gizmo import GizmoSpec, choose_unit, draw_gizmo
from .image import OUTPUT_SIZE, crop_pad_square_resize_rgba
from .mesh import Mesh
from .raster import BOARD_LIFT, Lighting, render

__all__ = ["Preview", "make_preview"]


@dataclass
class Preview:
    image: Image.Image  # 720 px square RGBA
    px_per_mm: float  # of the final image
    unit_mm: float | None  # the gizmo's main unit; None without a gizmo


def make_preview(
    mesh: Mesh,
    rot: np.ndarray,
    *,
    edges: bool = True,
    gizmo: bool = True,
    gizmo_unit: float | None = None,
    progress: Callable[[float], None] | None = None,
) -> Preview:
    """Render ``mesh`` in the view ``rot`` and frame it like the KiCad board renders.

    A KiCad board export gets a little lift in its colors, so its near-black packages keep their shading."""
    lighting = Lighting(lift=BOARD_LIFT) if mesh.stats.get("board") else Lighting()
    result = render(mesh, rot, lighting=lighting, edges=edges, progress=progress)
    framed = crop_pad_square_resize_rgba(Image.fromarray(result.image, "RGBA"))
    px_per_mm = result.px_per_mm * framed.scale
    image, unit = framed.image, None
    if gizmo:
        unit = gizmo_unit if gizmo_unit else choose_unit(px_per_mm)
        image = draw_gizmo(image, GizmoSpec(unit_mm=unit, px_per_mm=px_per_mm, rot=rot, size=OUTPUT_SIZE))
    return Preview(image, px_per_mm, unit)

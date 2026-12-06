# SPDX-License-Identifier: MIT
"""The board render through the BAC renderer: the same picture a structure part gets.

``kicad-cli pcb export glb`` writes the board with its 3D models, pads and silkscreen;
:mod:`bac_cad_preview` renders that file with its own shading, edge lines, framing and
scale gizmo. Two colors do not come with the export and are read here: the solder mask
(the BAC green, the board's own from its stackup, or one named on the command line) and
the copper finish, which colors the pads. The board edge is FR4, set by the renderer.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # bac_cad_preview brings numpy; imported where a render needs it, not for --help
    from bac_cad_preview.gltf import BoardColors
    from bac_cad_preview.preview import Preview

__all__ = [
    "ENGINES",
    "GLB_ARGS",
    "MASK_BOARD",
    "MASK_DEFAULT",
    "board_colors",
    "check_mask",
    "missing_models",
    "render_board",
    "stackup_colors",
]

ENGINES = ("bac", "kicad")
MASK_DEFAULT, MASK_BOARD = "default", "board"
# Pads and silkscreen as geometry, parts marked DNP left out, missing models replaced where KiCad can.
# Tracks and zones are not exported: under the mask they would only tint it, at many times the triangles.
GLB_ARGS = ("--subst-models", "--include-pads", "--include-silkscreen", "--no-dnp")
UNCOLORED = "#A9ADB2"  # a model without a material, as bac-cad-preview colors an uncolored STEP face

_MASK_RE = re.compile(r'\(layer\s+"F\.Mask"(?:\s*\([^()]*\))*?\s*\(color\s+"([^"]*)"\)')
_FINISH_RE = re.compile(r'\(copper_finish\s+"([^"]*)"\)')
_MISSING_RE = re.compile(r"Could not add 3D model for (\S+?)\.?\s*$", re.MULTILINE)


def check_mask(value: str) -> str:
    """A ``--mask-color`` or ``mask_color`` value as given, or ``ValueError``: default, board, a name or a hex color."""
    if value.strip().lower() not in (MASK_DEFAULT, MASK_BOARD):
        from bac_cad_preview.gltf import mask_color

        mask_color(value)
    return value.strip()


def stackup_colors(board: Path) -> tuple[str, str]:
    """The front mask color and the copper finish as the board's stackup names them; ``""`` where it has none."""
    try:
        text = board.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "", ""
    end = text.find("(net ")  # the stackup sits in (setup …), ahead of the nets and footprints
    head = text if end < 0 else text[:end]
    mask, finish = _MASK_RE.search(head), _FINISH_RE.search(head)
    return (mask.group(1) if mask else ""), (finish.group(1) if finish else "")


def board_colors(board: Path, mask: str) -> tuple[BoardColors, str]:
    """The colors of this render and a word for the ✓ line when the mask is not the default green."""
    from bac_cad_preview.gltf import DEFAULT_FINISH, DEFAULT_MASK, BoardColors, finish_color, mask_color

    stack_mask, stack_finish = stackup_colors(board)
    finish = finish_color(stack_finish or DEFAULT_FINISH)
    choice = mask.strip().lower()
    if choice == MASK_DEFAULT:
        return BoardColors(mask_color(DEFAULT_MASK), finish), ""
    if choice == MASK_BOARD:
        try:
            return BoardColors(mask_color(stack_mask or DEFAULT_MASK), finish), f"mask {stack_mask or DEFAULT_MASK}"
        except ValueError:  # a stackup color this palette does not know
            return BoardColors(mask_color(DEFAULT_MASK), finish), f"mask {stack_mask!r} unknown, green"
    return BoardColors(mask_color(mask), finish), f"mask {mask.strip()}"


def missing_models(output: str) -> list[str]:
    """The references kicad-cli found no 3D model for, from its (English) output; each once."""
    return list(dict.fromkeys(_MISSING_RE.findall(output or "")))


def render_board(glb: Path, colors: BoardColors, rotate: str) -> tuple[Preview, int]:
    """The framed preview of an exported board in the board view, and its triangle count."""
    from bac_cad_preview.camera import parse_rotate, view_rotation
    from bac_cad_preview.gltf import load_gltf
    from bac_cad_preview.mesh import hex_to_rgb
    from bac_cad_preview.preview import make_preview

    mesh = load_gltf(glb, hex_to_rgb(UNCOLORED), colors)
    return make_preview(mesh, view_rotation(parse_rotate(rotate), "zp")), mesh.n_triangles

# SPDX-License-Identifier: MIT
"""DNP in the schematic against DNP on the board.

``kicad-cli pcb export pos --exclude-dnp`` reads the footprints' attribute only, while the BOM comes from the
schematic. A part set DNP in the schematic without an Update PCB from Schematic would be in the centroid file
and not in the BOM. The schematic decides: the centroid and the panel are made from a copy of the board that
has its DNP parts marked.
"""

from __future__ import annotations

import shutil
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from bac_common import sexp
from bac_common.errors import ExternalToolError

from .freeze import reference_of, set_dnp_footprint

__all__ = ["Mismatch", "compare", "schematic_dnp", "write_marked"]


@dataclass(frozen=True)
class Mismatch:
    schematic: tuple[str, ...] = ()  # DNP in the schematic, fitted on the board
    board: tuple[str, ...] = ()  # DNP on the board, fitted in the schematic


def schematic_dnp(netlist: Path) -> dict[str, bool]:
    """``{reference: DNP}`` of a ``kicadxml`` netlist, which also lists parts excluded from the BOM."""
    try:
        root = ET.parse(netlist).getroot()  # noqa: S314 – kicad-cli's own output
    except (OSError, ET.ParseError) as exc:
        raise ExternalToolError("kicad-cli wrote no readable netlist.", str(exc)) from exc
    return {
        # KiCad's attribute has no value; a user field that happens to be called DNP has one
        comp.get("ref", ""): any(p.get("name") == "dnp" and p.get("value") is None for p in comp.findall("property"))
        for comp in root.iterfind("components/comp")
    }


def _is_dnp(footprint: sexp.Node) -> bool:
    attr = footprint.child("attr")
    return attr is not None and any(a.value == "dnp" for a in attr.atoms()[1:])


def _by_name(ref: str) -> tuple[str, int, str]:
    head = ref.rstrip("0123456789")
    return head, int(ref[len(head) :] or 0), ref


def compare(schematic: dict[str, bool], board: Path) -> Mismatch:
    """Where the two disagree; references only one of them has are not compared."""
    _, root = sexp.parse_file(board)
    missing, extra = set(), set()
    for node in root.children("footprint"):
        ref = reference_of(node)
        if ref in schematic and schematic[ref] != _is_dnp(node):
            (missing if schematic[ref] else extra).add(ref)
    return Mismatch(tuple(sorted(missing, key=_by_name)), tuple(sorted(extra, key=_by_name)))


def write_marked(board: Path, references: tuple[str, ...], folder: Path) -> Path:
    """A copy of ``board`` in ``folder`` with ``references`` DNP, its project and rules files beside it."""
    text, root = sexp.parse_file(board)
    edits: list[sexp.Edit] = []
    for node in root.children("footprint"):
        if reference_of(node) in references:
            set_dnp_footprint(text, node, edits)
    folder.mkdir(parents=True, exist_ok=True)
    copy = folder / board.name
    copy.write_text(sexp.apply_edits(text, edits), encoding="utf-8")
    for suffix in (".kicad_pro", ".kicad_dru"):
        if board.with_suffix(suffix).is_file():
            shutil.copyfile(board.with_suffix(suffix), copy.with_suffix(suffix))
    return copy

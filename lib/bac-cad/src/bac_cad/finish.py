# SPDX-License-Identifier: MIT
"""Anodize compensation: from finished sizes to machining sizes.

Anodizing converts the surface to oxide; a share ``growth`` of the coating thickness builds outward, the rest
goes into the metal. Every anodized surface therefore ends up ``g = growth * coating`` outside the surface the
machine cut. To land on the finished (drawing) size, each surface is machined ``g`` inside its finished
position, that is ``g`` into the material:

- a material size between two coated faces (wall, block, rail width) shrinks by ``2 g``;
- a cut size between two coated faces (hole, slot, pocket width) grows by ``2 g``;
- a single face moves ``g`` towards the material side;
- a convex edge radius shrinks by ``g``, a concave one (tool radius) grows by ``g``;
- positions of holes and planes of symmetry stay where they are.

Part modules write finished sizes and pass them through one :class:`Finish`. ``Finish.NONE`` (coating 0)
builds the finished geometry itself, for fit checks, FDM prints and reference assemblies. Masked surfaces and
tap drill holes use ``Finish.NONE`` locally (``finish.masked``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

__all__ = ["Finish", "PRESETS"]


@dataclass(frozen=True, slots=True)
class Finish:
    """coating: oxide thickness in µm; growth: share of it that builds outward (0..1)."""

    coating: float = 0.0
    growth: float = 0.5
    name: str = "nominal"

    def __post_init__(self):
        if self.coating < 0:
            raise ValueError(f"coating must be >= 0 µm, got {self.coating:g}")
        if not 0.0 <= self.growth <= 1.0:
            raise ValueError(f"growth must be between 0 and 1, got {self.growth:g}")

    @property
    def g(self) -> float:
        """outward growth per surface in mm"""
        return self.growth * self.coating / 1000.0

    @property
    def masked(self) -> Finish:
        """the finish of a surface that stays bare: no offset"""
        return NOMINAL

    @property
    def is_nominal(self) -> bool:
        return self.g == 0.0

    def body(self, size: float) -> float:
        """material size between two coated faces (wall thickness, block width)"""
        return size - 2 * self.g

    def cut(self, size: float) -> float:
        """cut size between two coated faces (hole diameter, slot width)"""
        return size + 2 * self.g

    def face(self, pos: float, material: int) -> float:
        """position of a single face; material = +1 if the material lies on the + side of it, -1 if on the - side"""
        if material not in (1, -1):
            raise ValueError("material must be +1 or -1")
        return pos + material * self.g

    def convex(self, r: float) -> float:
        """convex edge radius (rounded outside edge)"""
        return r - self.g

    def concave(self, r: float) -> float:
        """concave edge radius (inside corner, tool radius)"""
        return r + self.g

    def chamfer(self, d: float) -> float:
        """leg of a 45 deg chamfer on a convex edge, measured from the machined faces"""
        return d - (2 - math.sqrt(2)) * self.g

    def tag(self) -> str:
        """short label for file names and reports"""
        return self.name if self.name != "custom" else f"c{self.coating:g}g{self.growth:g}"

    @classmethod
    def parse(cls, text: str, growth: float = 0.5) -> Finish:
        """'none' | 'nominal' | 'dev' | 'flight' | a coating in µm ('12.5')"""
        key = text.strip().lower()
        if key in ("none", "nominal", "0", ""):
            return NOMINAL
        if key in PRESETS:
            return cls(PRESETS[key].coating, growth, key)
        try:
            um = float(key)
        except ValueError:
            raise ValueError(f"unknown finish {text!r} (none, dev, flight or a coating in µm)") from None
        return cls(um, growth, "custom") if um else NOMINAL


NOMINAL = Finish(0.0, 0.5, "nominal")
Finish.NONE = NOMINAL  # type: ignore[attr-defined]

# Release defaults (decided 2026-11-29): generic coatings, not vendor values.
PRESETS = {
    "dev": Finish(15.0, 0.5, "dev"),  # Type II, lower end of 15–20 µm
    "flight": Finish(25.0, 0.5, "flight"),  # Type III, lower end of 25–30 µm
}

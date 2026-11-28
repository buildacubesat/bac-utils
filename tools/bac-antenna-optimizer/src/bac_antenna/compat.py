# SPDX-License-Identifier: MIT
"""Spellings the optimizer wrote before 0.8.0 and reads once more.

0.8.0 moved every name to American spelling. Three places hold the old
names outside the code: diagnostics files of earlier runs, report templates
that sit next to an antenna, and antenna types written against the
:class:`~bac_antenna.geometry.Model` of 0.7. Each is still read, with one
note on stderr per name; the release after 0.8.0 drops this module.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Keys of openems_diagnostics.json.
DIAGNOSTIC_KEYS = {
    "hybrid_load_fraction_at_primary_centre": "hybrid_load_fraction_at_primary_center",  # convention-check: allow S2
    "per_port_at_primary_centre": "per_port_at_primary_center",  # convention-check: allow S2
    "power_cross_check_primary_centre": "power_cross_check_primary_center",  # convention-check: allow S2
}

# Placeholders of the report templates.
TEMPLATE_KEYS = {
    "centre_mhz": "center_mhz",  # convention-check: allow S2
    "gain_centre": "gain_center",  # convention-check: allow S2
}

_noted: set[str] = set()


def note(old: str, new: str, where: str) -> None:
    """One line on stderr the first time an old name is met."""
    if old not in _noted:
        _noted.add(old)
        print(f"note: {where} uses `{old}`, the spelling before 0.8.0 – it is now `{new}`.", file=sys.stderr)


def read_diagnostics(path: Path) -> dict:
    """``openems_diagnostics.json`` with the keys of this version, whichever version wrote it; ``{}`` when absent."""
    if not path.exists():
        return {}
    diag = json.loads(path.read_text())
    for old, new in DIAGNOSTIC_KEYS.items():
        if old in diag:
            diag.setdefault(new, diag.pop(old))
            note(old, new, path.name)
    return diag

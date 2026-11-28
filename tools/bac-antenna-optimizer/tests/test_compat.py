# SPDX-License-Identifier: MIT
"""The spellings before 0.8.0 are still read, each with one note on stderr."""

from __future__ import annotations

import json

from bac_antenna import compat
from bac_antenna.geometry import Model
from bac_antenna.report.manifest import render


def test_diagnostics_of_an_earlier_run_are_read_with_the_new_keys(tmp_path, capsys):
    compat._noted.clear()
    path = tmp_path / "openems_diagnostics.json"
    old = {
        "probe_resonance_hz": 2.245e9,
        "hybrid_load_fraction_at_primary_centre": 0.032,  # convention-check: allow S2
        "per_port_at_primary_centre": {"s11_db": -15.0},  # convention-check: allow S2
    }
    path.write_text(json.dumps(old))
    diag = compat.read_diagnostics(path)
    assert diag == {
        "probe_resonance_hz": 2.245e9,
        "hybrid_load_fraction_at_primary_center": 0.032,
        "per_port_at_primary_center": {"s11_db": -15.0},
    }
    err = capsys.readouterr().err
    assert err.count("note:") == 2 and "the spelling before 0.8.0" in err
    compat.read_diagnostics(path)
    assert capsys.readouterr().err == ""  # one note per name and process


def test_diagnostics_absent_or_current(tmp_path, capsys):
    assert compat.read_diagnostics(tmp_path / "none.json") == {}
    path = tmp_path / "d.json"
    path.write_text(json.dumps({"hybrid_load_fraction_at_primary_center": 0.1}))
    assert compat.read_diagnostics(path) == {"hybrid_load_fraction_at_primary_center": 0.1}
    assert capsys.readouterr().err == ""


def test_templates_may_still_use_the_old_placeholders(capsys):
    compat._noted.clear()
    context = {"band": {"center_mhz": "2245", "gain_center": "5.1"}}
    old = "{{ band.centre_mhz }} MHz, {{ band.gain_centre }} dBic"  # convention-check: allow S2
    assert render(old, context) == render("{{ band.center_mhz }} MHz, {{ band.gain_center }} dBic", context)
    assert capsys.readouterr().err.count("note: a template uses") == 2
    missing: list[str] = []
    assert render("{{ band.nothing }}", context, missing) == "–" and missing == ["band.nothing"]


def test_an_antenna_type_of_0_7_may_still_pass_the_old_phase_center(capsys):
    compat._noted.clear()
    model = Model(primitives=(), ports=(), fixed_lines={}, phase_centre=(0.0, 0.0, 1.6))  # convention-check: allow S2
    assert model.phase_center == (0.0, 0.0, 1.6)
    assert model == Model(primitives=(), ports=(), fixed_lines={}, phase_center=(0.0, 0.0, 1.6))
    assert "an antenna type uses" in capsys.readouterr().err

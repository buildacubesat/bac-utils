# SPDX-License-Identifier: MIT
"""Headless checks: the default figures, the settings file in both directions, and the refusals."""

import tomllib

import pytest
from bac_magnetorquer_coil import build_layout, config_from_dict, evaluate

import notebook_harness as h

NOTEBOOK = h.notebook_path("bac_magnetorquer_explorer")
LOADED = """
name = "Test panel"
tool = "bac_magnetorquer_coil"

[coil]
track_width = 0.4
layers = 2
max_turns = 5
copper_outer_um = 105

[drive]
voltage = 20.0
duty = 0.5

[orbit]
altitude_km = 525
"""


@pytest.fixture(scope="module")
def defaults():
    return h.run(NOTEBOOK)[2]


@pytest.fixture(scope="module")
def loaded():
    return h.run(NOTEBOOK, LOADED)[2]


def test_defaults_are_the_tool_defaults(defaults):
    assert defaults["cfg"] == config_from_dict({})
    assert defaults["res"].turns_per_layer == 22
    assert defaults["res"].dipole_am2 == pytest.approx(0.0501, abs=1e-4)
    assert defaults["res"].dipole_hot_am2 == pytest.approx(0.0399, abs=1e-4)
    assert defaults["res"].power_w == pytest.approx(0.2026, abs=1e-4)
    assert defaults["clamped"] == [] and defaults["profile_error"] == ""


def test_sweep_goes_through_the_present_setting(defaults):
    points = defaults["sweep_points"]
    assert len(points) == 11
    now = points[(points["x"] - 0.2).abs() < 1e-9]["y"].iloc[0]
    assert now == pytest.approx(defaults["res"].dipole_hot_am2)
    assert points["y"].is_monotonic_increasing


def test_loaded_settings_reach_the_result(loaded):
    cfg = loaded["cfg"]
    assert (cfg.coil.track_width, cfg.coil.layers, cfg.coil.copper_outer_um) == (0.4, 2, 105.0)
    assert loaded["res"].turns_per_layer == 5
    assert cfg.drive.duty == 0.5  # not on the panel, kept from the file
    assert cfg.drive.voltage == 12.0 and loaded["clamped"] == ["drive.voltage = 20, now 12"]
    assert loaded["profile_ignored"] == ["orbit"]
    assert loaded["profile_name"] == "Test panel"


def test_saved_settings_load_in_the_tool(loaded):
    data = tomllib.loads(loaded["profile_toml"])
    assert data["name"] == "Test panel" and data["tool"] == "bac_magnetorquer_explorer"
    cfg = config_from_dict(data)
    assert cfg == loaded["cfg"]
    assert evaluate(cfg, build_layout(cfg)).dipole_am2 == pytest.approx(loaded["res"].dipole_am2)


def test_report_carries_the_figures_and_the_settings(defaults):
    report = defaults["report_md"]
    assert "| Dipole Moment | 0.0501 | A·m² |" in report
    assert "track_width = 0.2" in report and "\n## Assumptions" in report


def test_bad_file_keeps_the_defaults():
    defs = h.run(NOTEBOOK, "[coil]\ntrackwidth = 1\n")[2]
    assert "unknown setting 'coil.trackwidth'" in defs["profile_error"]
    assert defs["cfg"] == config_from_dict({})

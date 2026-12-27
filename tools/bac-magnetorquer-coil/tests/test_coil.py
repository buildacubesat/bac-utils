# SPDX-License-Identifier: MIT
import math
import tomllib

import numpy as np
import pytest
from bac_magnetorquer_coil import build_layout, evaluate, load_board, load_config
from bac_magnetorquer_coil.board import import_kicad
from bac_magnetorquer_coil.config import config_from_dict, to_toml
from bac_magnetorquer_coil.geometry import GUARD, clearances
from bac_magnetorquer_coil.kicad import export, fit_primitives
from bac_magnetorquer_coil.model import ALPHA_CU, RHO_CU_20, enclosed_area, loop_inductance, path_length
from bac_magnetorquer_coil.sweep import parse_vary, run
from shapely.geometry import LineString, Point

TOL = 1e-4  # mm

CASES = [
    {},
    {"coil.pack": "inner"},
    {"coil.layers": 2, "coil.track_width": 0.3, "coil.track_spacing": 0.2},
    {"coil.layers": 6, "coil.track_width": 0.15, "coil.track_spacing": 0.1, "coil.jog_length": 2.0},
    {"coil.layers": 2, "coil.track_width": 0.5, "coil.track_spacing": 0.25, "coil.corner_radius": 2.0},
    {"coil.direction": "cw", "coil.margin_outer": 2.0, "coil.margin_inner": 1.5, "tabs.a.along": 30.0},
    {"mtq_b.tab": "", "coil.layers": 2},
    {"tabs.a.along": -40.0, "tabs.b.along": 30.0},
]


@pytest.fixture(scope="module", params=range(len(CASES)))
def case(request):
    cfg = load_config(overrides=CASES[request.param])
    lay = build_layout(cfg)
    return cfg, lay


def test_preset_matches_the_placeholder():
    board = load_board()
    assert board.size == pytest.approx((79.2, 218.4), abs=1e-6)
    assert len(board.holes) == 6
    assert {(abs(h.x), abs(h.y)) for h in board.holes} == {(29.6, 0.0), (29.6, 55.0)}
    x0, y0, x1, y1 = board.apertures[0].bounds
    assert (x1 - x0, y1 - y0) == pytest.approx((46.2, 185.4), abs=1e-5)
    assert board.thickness == 1.6


def test_default_turn_count_follows_the_narrowest_section():
    cfg = load_config()
    c = cfg.coil
    pitch = c.track_width + c.track_spacing + GUARD
    keepout = 5.5 / 2 + c.hole_clearance + GUARD
    outside = 39.6 - c.margin_outer - GUARD - (29.6 + keepout)
    inside = (29.6 - keepout) - (23.1 + c.margin_inner + GUARD)
    expected = sum(math.floor((band + c.track_spacing + GUARD) / pitch) for band in (outside, inside))
    assert build_layout(cfg).turns_per_layer == expected == 22


def test_clearances_hold(case):
    cfg, lay = case
    c = cfg.coil
    assert lay.turns_per_layer > 3
    assert not lay.warnings
    gaps = clearances(lay)
    assert gaps["turn_to_turn"] >= c.track_spacing
    assert gaps["to_board_edge"] >= c.margin_outer
    assert gaps["to_aperture"] >= c.margin_inner
    assert gaps["to_hole_pad"] >= c.hole_clearance


def test_layers_form_one_conductor(case):
    cfg, lay = case
    assert len(lay.paths) == cfg.coil.layers
    for a, b, via in zip(lay.paths, lay.paths[1:], lay.vias, strict=False):
        assert np.allclose(a[-1], b[0], atol=1e-9)
        assert np.allclose(a[-1], (via.x, via.y), atol=1e-9)
    assert np.allclose(lay.paths[0][0], lay.pads["MTQ_A"])
    assert set(lay.feeds) == {"MTQ_A", "MTQ_B"}


def test_no_layer_comes_closer_to_itself_than_the_spacing(case):
    cfg, lay = case
    c = cfg.coil
    r = (c.track_width + c.track_spacing) / 2 - 1e-4
    for path in lay.paths:
        line = LineString(path)
        swept = line.buffer(r, quad_segs=16).area
        # corners cost a little swept area (about 0.6 r² per layer), overlaps cost far more
        assert swept == pytest.approx(line.length * 2 * r + math.pi * r * r, abs=0.8 * r * r + 0.005)


def test_jogs_keep_the_full_pitch():
    cfg = load_config()
    lay = build_layout(cfg)
    c = cfg.coil
    pitch = c.track_width + c.track_spacing + GUARD
    for path in lay.paths:
        d = np.diff(path, axis=0)
        jogs = np.where(
            (np.abs(np.abs(d[:, 0]) - pitch) < 0.05 * pitch) & (np.abs(np.abs(d[:, 1]) - c.jog_length) < 0.1)
        )[0]
        assert len(jogs) == lay.turns_per_layer - 1
        for i, j in zip(jogs, jogs[1:], strict=False):
            unit = d[i] / np.linalg.norm(d[i])
            rel = path[j] - path[i]
            assert abs(rel[0] * unit[1] - rel[1] * unit[0]) == pytest.approx(pitch, abs=1e-6)


def test_vias_and_pads_clear_other_copper(case):
    cfg, lay = case
    c = cfg.coil
    need = cfg.via.diameter / 2 + c.track_width / 2 + c.track_spacing - TOL
    lines = [LineString(p) for p in lay.paths]
    for via in lay.vias:
        for i, line in enumerate(lines):
            if i not in (via.layer_a, via.layer_b):
                assert line.distance(Point(via.x, via.y)) >= need
    for a in lay.vias:
        for b in lay.vias:
            if a is not b:
                assert math.hypot(a.x - b.x, a.y - b.y) >= cfg.via.diameter + c.track_spacing - TOL


def test_winding_keeps_one_sense(case):
    cfg, lay = case
    sign = 1 if cfg.coil.direction == "ccw" else -1
    for path in lay.paths:
        assert sign * enclosed_area(path) > 0
    assert sign * enclosed_area(np.vstack(lay.paths)) > 0


def test_figures_match_a_hand_calculation():
    cfg = load_config(overrides={"coil.layers": 2, "environment.temp_c": 60.0, "drive.driver_resistance": 1.5})
    lay = build_layout(cfg)
    res = evaluate(cfg, lay)
    length = sum(path_length(p) for p in lay.paths) * 1e-3
    rho = RHO_CU_20 * (1 + ALPHA_CU * 40)
    resistance = rho * length / (0.2e-3 * 35e-6)
    assert res.resistance_ohm == pytest.approx(resistance, rel=1e-9)
    assert cfg.drive.voltage == 5.0
    current = 5.0 / (resistance + 1.5)
    assert res.current_a == pytest.approx(current, rel=1e-9)
    assert res.dipole_am2 == pytest.approx(current * res.area_m2, rel=1e-9)
    assert res.power_w == pytest.approx(current * 5.0, rel=1e-9)
    assert res.resistance_cold_ohm < res.resistance_ohm < res.resistance_hot_ohm
    # two layers of full turns, MTQ_B on the far tab drops about half a turn
    assert 2 * lay.turns_per_layer - 1 < res.turns_effective < 2 * lay.turns_per_layer


def test_area_of_the_winding_is_the_sum_of_its_turns():
    cfg = load_config(overrides={"coil.layers": 2, "mtq_b.tab": ""})
    lay = build_layout(cfg)
    res = evaluate(cfg, lay)
    rings = sum(abs(enclosed_area(r[:-1])) for r in lay.rings) * 1e-6
    assert res.area_m2 == pytest.approx(2 * rings, rel=0.01)


def test_current_limit_caps_the_current():
    res = evaluate(load_config(overrides={"drive.current_limit": 0.01}))
    assert res.current_limited and res.current_a == 0.01


def test_target_is_judged_at_the_hot_end():
    res = evaluate(load_config(overrides={"coil.track_width": 0.6, "coil.layers": 2}))
    assert res.dipole_target_am2 == 0.1
    assert res.target_fraction_hot == pytest.approx(res.dipole_hot_am2 / 0.1)
    assert res.target_fraction_hot < res.target_fraction
    assert res.target_fraction > 1
    assert res.power_at_target_w == pytest.approx(res.power_w * 0.1 / res.dipole_am2)
    low = evaluate(load_config(overrides={"drive.voltage": 1.8}))
    assert low.target_fraction < 1 and low.power_at_target_w == 0.0


def test_loop_inductance_of_a_square_loop():
    # square loop, side a, round wire radius r, low frequency:
    # L = 2 mu0 a / pi * (ln(a / r) - 0.524); the wire's mean geometric distance is r * exp(-1/4)
    a, r = 0.1, 1e-3
    expected = 2 * 4e-7 * math.pi * a / math.pi * (math.log(a / r) - 0.524)
    assert loop_inductance(a, a, r * math.exp(-0.25)) == pytest.approx(expected, rel=2e-3)


def test_keepout_is_routed_around():
    cfg = load_config()
    base = build_layout(cfg).turns_per_layer
    from bac_magnetorquer_coil.config import Keepout

    cfg.keepouts = [Keepout(shape="circle", x=32.0, y=30.0, d=3.0)]
    lay = build_layout(cfg)
    assert clearances(lay)["to_keepout"] >= cfg.coil.keepout_clearance
    assert clearances(lay)["turn_to_turn"] >= cfg.coil.track_spacing
    assert 0 < lay.turns_per_layer <= base


def test_max_turns_and_tab_position():
    lay = build_layout(load_config(overrides={"coil.max_turns": 5, "tabs.a.along": -20.0}))
    assert lay.turns_per_layer == 5
    assert lay.pads["MTQ_A"][1] == -20.0
    assert lay.feeds["MTQ_A"][1] == pytest.approx(-20.0, abs=1e-6)


def test_warnings_for_odd_layers_and_thin_margins():
    lay = build_layout(load_config(overrides={"coil.layers": 3}))
    assert any("odd" in w for w in lay.warnings)
    lay = build_layout(load_config(overrides={"coil.margin_outer": 0.4}))
    assert any("margin_outer" in w for w in lay.warnings)
    lay = build_layout(load_config(overrides={"coil.track_spacing": 0.05}))
    assert any("min_space" in w for w in lay.warnings)
    # clockwise, the vias and jogs run from the tab toward the hole at y = 0
    lay = build_layout(load_config(overrides={"coil.direction": "cw"}))
    assert any("straight run" in w for w in lay.warnings)


def test_tab_edges_take_the_old_spelling():
    tabs = [{"name": "a", "edge": "x-"}, {"name": "b", "edge": "XP"}]
    assert [t.edge for t in config_from_dict({"tabs": tabs}).tabs] == ["xm", "xp"]
    with pytest.raises(ValueError, match="'xm' or 'xp'"):
        config_from_dict({"tabs": [{"name": "a", "edge": "left"}], "mtq_b": {"tab": ""}})


def test_settings_survive_a_round_trip():
    cfg = config_from_dict(
        {"keepouts": [{"x": 32.0, "y": 40.0, "d": 3.0, "note": 'the "cell" joint'}], "mtq_b": {"tab": "", "x": 1.5}},
        overrides={"coil.track_width": 0.33},
    )
    text = to_toml(cfg, {"name": "Test", "tool": "bac_magnetorquer_coil", "tool_version": "0.3.0"})
    assert config_from_dict(tomllib.loads(text)) == cfg


def test_unknown_setting_is_rejected():
    with pytest.raises(ValueError):
        load_config(overrides={"coil.trackwidth": 0.2})
    with pytest.raises(ValueError):
        load_config(overrides={"coil.pack": "middle"})


def test_arc_fit_follows_the_polyline():
    lay = build_layout(load_config(overrides={"coil.layers": 2, "coil.max_turns": 6}))
    path = lay.paths[0]
    prims = fit_primitives(path)
    assert sum(p[0] == "arc" for p in prims) > 20
    assert len(prims) < len(path) / 4
    line = LineString(path)
    for prim in prims:
        for pt in prim[1:]:
            assert line.distance(Point(pt)) < 0.004
    assert np.allclose(prims[0][1], path[0]) and np.allclose(prims[-1][-1], path[-1])
    for a, b in zip(prims, prims[1:], strict=False):
        assert np.allclose(a[-1], b[1])


def test_kicad_export_is_balanced(tmp_path):
    lay = build_layout(load_config(overrides={"coil.max_turns": 4}))
    text = export(lay, tmp_path / "coil.kicad_pcb").read_text()
    assert text.count("(") == text.count(")")
    assert text.count("(via ") == 3
    for name in ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu"):
        assert f'(layer "{name}") (net 1)' in text


def test_import_reads_outline_and_holes(tmp_path):
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text(
        """(kicad_pcb (version 20240108) (general (thickness 1.0))
  (gr_rect (start 100 100) (end 200 140) (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts") (uuid "a"))
  (gr_rect (start 120 110) (end 180 130) (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts") (uuid "b"))
  (gr_line (start 0 0) (end 5 5) (layer "F.SilkS") (uuid "c"))
  (footprint "MountingHole:MountingHole_3.2mm_M3" (layer "F.Cu") (at 110 120)
    (pad "1" thru_hole circle (at 0 0) (size 5.5 5.5) (drill 3.2) (layers "*.Cu")))
)"""
    )
    board = import_kicad(pcb)
    assert board.size == pytest.approx((40.0, 100.0))  # long axis turned to y
    assert len(board.apertures) == 1 and board.thickness == 1.0
    assert [(h.drill, h.pad) for h in board.holes] == [(3.2, 5.5)]
    assert abs(board.holes[0].y) == pytest.approx(40.0) and board.holes[0].x == pytest.approx(0.0)


def test_sweep_grid():
    key, values = parse_vary("coil.track_width=0.2:0.4:0.1")
    assert key == "coil.track_width" and values == [0.2, 0.3, 0.4]
    rows = run(load_config(overrides={"coil.max_turns": 3}), [(key, values), parse_vary("coil.layers=2,4")])
    assert len(rows) == 6
    assert all(r["turns_per_layer"] == 3 for r in rows)
    by = {(r["coil.track_width"], r["coil.layers"]): r for r in rows}
    assert by[(0.4, 2)]["resistance_ohm"] < by[(0.2, 2)]["resistance_ohm"]

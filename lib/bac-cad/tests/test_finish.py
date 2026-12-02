# SPDX-License-Identifier: MIT
import math

import pytest

from bac_cad.finish import NOMINAL, PRESETS, Finish


def test_presets_are_the_release_defaults():
    assert PRESETS["dev"].coating == 15.0
    assert PRESETS["flight"].coating == 25.0
    assert Finish.parse("dev").g == pytest.approx(0.0075)
    assert Finish.parse("flight").g == pytest.approx(0.0125)


def test_nominal_changes_nothing():
    f = Finish.parse("none")
    assert f is NOMINAL and f.is_nominal
    assert f.body(12.5) == 12.5 and f.cut(2.5) == 2.5 and f.face(1.0, 1) == 1.0
    assert f.convex(1.5) == 1.5 and f.concave(1.0) == 1.0 and f.chamfer(0.5) == 0.5


def test_offsets_move_every_surface_into_the_material():
    f = Finish(20.0, 0.5)  # g = 10 µm
    assert f.body(12.5) == pytest.approx(12.48)
    assert f.cut(2.5) == pytest.approx(2.52)
    assert f.face(0.0, +1) == pytest.approx(0.01)  # material on the + side: the face moves +g
    assert f.face(12.5, -1) == pytest.approx(12.49)
    assert f.convex(1.5) == pytest.approx(1.49)
    assert f.concave(1.0) == pytest.approx(1.01)


def test_chamfer_plane_moves_by_g():
    f = Finish(20.0, 0.5)
    g, d = f.g, 1.5
    # finished chamfer plane x + y = d; machined faces at x = y = g, chamfer plane x + y = d + sqrt(2) g
    leg = f.chamfer(d)
    assert (g + leg) + g == pytest.approx(d + math.sqrt(2) * g)


def test_growth_ratio():
    assert Finish(25.0, 0.0).g == 0.0
    assert Finish(25.0, 1.0).g == pytest.approx(0.025)
    assert Finish.parse("12", growth=0.4).g == pytest.approx(0.0048)
    assert Finish.parse("12").tag() == "c12g0.5"


@pytest.mark.parametrize("bad", ["-1", "lots"])
def test_bad_values(bad):
    with pytest.raises(ValueError):
        Finish.parse(bad)


def test_growth_out_of_range():
    with pytest.raises(ValueError):
        Finish(10.0, 1.5)

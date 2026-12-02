# SPDX-License-Identifier: MIT
import math

import pytest

from bac_cad import chain, circles


def test_square_with_rounded_corners():
    segs = chain.segments([(0, 0), (10, 0), (10, 10), (0, 10)], [1, 1, 1, 1], closed=True)
    assert [s[0] for s in segs] == ["L", "A"] * 4
    arcs = [s for s in segs if s[0] == "A"]
    assert all(s[5] == 1 for s in arcs)
    assert arcs[0][4] == pytest.approx((9.0, 1.0))  # center of the corner at (10, 0)
    pts = chain.sample(segs, 0.05)
    assert max(math.hypot(x - 5, y - 5) for x, y in pts) < math.hypot(5, 5)


def test_open_chain_keeps_its_ends_sharp():
    segs = chain.segments([(0, 0), (10, 0), (10, 10)], [5, 2, 5])
    assert segs[0][1] == (0.0, 0.0) and segs[-1][2] == (10.0, 10.0)
    assert sum(1 for s in segs if s[0] == "A") == 1


def test_belt_around_two_pulleys():
    segs = circles.segments([(0, 0, 2), (10, 0, 2)])
    lines = [s for s in segs if s[0] == "L"]
    assert len(lines) == 2
    assert all(abs(abs(s[1][1]) - 2) < 1e-9 for s in lines)

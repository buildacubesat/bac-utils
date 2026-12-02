# SPDX-License-Identifier: MIT
"""Closed outlines made of circles joined by their common tangents (a 'belt' around pulleys): each element
is (cx, cy, r) with r > 0 for a convex arc (turning left, counter-clockwise outline) and r < 0 for a concave
one; r = 0 is a sharp corner. Pure Python, shared by the builder and the fitter."""

import math


def tangent(c1, r1, c2, r2):
    """tangent line leaving circle 1 and arriving at circle 2 (signed radii, centers on the left for r > 0)
    -> (p1, p2)"""
    dx, dy = c2[0] - c1[0], c2[1] - c1[1]
    L = math.hypot(dx, dy)
    dr = r2 - r1
    if L < 1e-9:
        raise ValueError("coincident centers")
    base = math.atan2(dy, dx)
    a = math.acos(max(-1.0, min(1.0, dr / L)))  # D.n = r2 - r1
    for phi in (base + a, base - a):
        n = (math.cos(phi), math.sin(phi))  # left normal of the direction
        d = (n[1], -n[0])
        p1 = (c1[0] - r1 * n[0], c1[1] - r1 * n[1])
        p2 = (c2[0] - r2 * n[0], c2[1] - r2 * n[1])
        if (p2[0] - p1[0]) * d[0] + (p2[1] - p1[1]) * d[1] >= -1e-6:
            return p1, p2
    raise ValueError("no forward tangent")


def segments(elems):
    """closed loop -> [('L', p0, p1) | ('A', p0, pm, p1, center, r)]"""
    n = len(elems)
    tans = []
    for i in range(n):
        (x1, y1, r1), (x2, y2, r2) = elems[i], elems[(i + 1) % n]
        tans.append(tangent((x1, y1), r1, (x2, y2), r2))
    out = []
    for i in range(n):
        p_in = tans[i - 1][1]
        p_out = tans[i][0]
        x, y, r = elems[i]
        if r != 0 and math.hypot(p_out[0] - p_in[0], p_out[1] - p_in[1]) > 1e-9:
            a0 = math.atan2(p_in[1] - y, p_in[0] - x)
            a1 = math.atan2(p_out[1] - y, p_out[0] - x)
            sweep = (a1 - a0) % (2 * math.pi) if r > 0 else -((a0 - a1) % (2 * math.pi))
            am = a0 + sweep / 2
            R = abs(r)
            out.append(("A", p_in, (x + R * math.cos(am), y + R * math.sin(am)), p_out, (x, y), R))
        p0, p1 = tans[i]
        if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) > 1e-9:
            out.append(("L", p0, p1))
    return out


def sample(segs, step=0.05):
    pts = []
    for s in segs:
        if s[0] == "L":
            (x0, y0), (x1, y1) = s[1], s[2]
            k = max(1, int(math.hypot(x1 - x0, y1 - y0) / step))
            pts += [(x0 + (x1 - x0) * i / k, y0 + (y1 - y0) * i / k) for i in range(k)]
        else:
            _, p0, pm, p1, c, r = s
            a0 = math.atan2(p0[1] - c[1], p0[0] - c[0])
            am = math.atan2(pm[1] - c[1], pm[0] - c[0])
            half = (am - a0 + math.pi) % (2 * math.pi) - math.pi
            sweep = 2 * half
            k = max(2, int(abs(sweep) * r / step))
            pts += [
                (c[0] + r * math.cos(a0 + sweep * i / k), c[1] + r * math.sin(a0 + sweep * i / k)) for i in range(k)
            ]
    return pts

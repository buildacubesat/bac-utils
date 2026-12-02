# SPDX-License-Identifier: MIT
"""Filleted polylines: corner points plus a radius per corner -> lines and true arcs.
Pure Python (no FreeCAD), so the same definition is used for building and for fitting."""

import math


def segments(corners, radii, closed=False):
    """corners: [(a, b), ...]; radii: one per corner (0 = sharp; the end points of an open chain are
    never rounded). -> list of ('L', p0, p1) and ('A', p0, pm, p1, center, r)."""
    n = len(corners)
    P = [tuple(map(float, c)) for c in corners]

    def unit(a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy)
        return (dx / L, dy / L)

    ins, outs, arcs = {}, {}, {}
    idx = range(n) if closed else range(1, n - 1)
    for i in idx:
        r = radii[i] if radii else 0.0
        if r <= 0:
            continue
        a, b, c = P[i - 1], P[i], P[(i + 1) % n]
        d1, d2 = unit(a, b), unit(b, c)
        cr = d1[0] * d2[1] - d1[1] * d2[0]
        th = math.acos(max(-1.0, min(1.0, d1[0] * d2[0] + d1[1] * d2[1])))
        if th < 1e-9:
            continue
        t = r * math.tan(th / 2)
        t1 = (b[0] - d1[0] * t, b[1] - d1[1] * t)
        t2 = (b[0] + d2[0] * t, b[1] + d2[1] * t)
        s = 1.0 if cr > 0 else -1.0
        cen = (t1[0] - s * d1[1] * r, t1[1] + s * d1[0] * r)
        mx, my = b[0] - cen[0], b[1] - cen[1]
        L = math.hypot(mx, my)
        pm = (cen[0] + mx / L * r, cen[1] + my / L * r)
        ins[i], outs[i], arcs[i] = t1, t2, ("A", t1, pm, t2, cen, r)
    out = []
    m = n if closed else n - 1
    for i in range(m):
        j = (i + 1) % n
        p0 = outs.get(i, P[i])
        p1 = ins.get(j, P[j])
        if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) > 1e-7:
            out.append(("L", p0, p1))
        if j in arcs and (closed or j < n - 1):
            out.append(arcs[j])
    return out


def sample(segs, step=0.05):
    """points along the segments (for fitting / comparison)"""
    pts = []
    for s in segs:
        if s[0] == "L":
            (x0, y0), (x1, y1) = s[1], s[2]
            L = math.hypot(x1 - x0, y1 - y0)
            k = max(1, int(L / step))
            pts += [(x0 + (x1 - x0) * i / k, y0 + (y1 - y0) * i / k) for i in range(k + 1)]
        else:
            _, p0, pm, p1, c, r = s
            a0 = math.atan2(p0[1] - c[1], p0[0] - c[0])
            a1 = math.atan2(p1[1] - c[1], p1[0] - c[0])
            am = math.atan2(pm[1] - c[1], pm[0] - c[0])

            # go from a0 to a1 through am
            tau = 2 * math.pi
            if (am - a0) % tau > (a1 - a0) % tau:
                a1 = a0 - ((a0 - a1) % tau)
            else:
                a1 = a0 + (a1 - a0) % tau
            k = max(2, int(abs(a1 - a0) * r / step))
            pts += [
                (c[0] + r * math.cos(a0 + (a1 - a0) * i / k), c[1] + r * math.sin(a0 + (a1 - a0) * i / k))
                for i in range(k + 1)
            ]
    return pts

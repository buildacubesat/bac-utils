# SPDX-License-Identifier: MIT
"""Preview drawing of a layout: whole board plus two close-ups."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Circle, PathPatch  # noqa: E402
from matplotlib.path import Path as MplPath  # noqa: E402

from .geometry import MTQ_A, Layout  # noqa: E402
from .labels import figure_label, figure_scale, setting_label  # noqa: E402
from .model import Result  # noqa: E402

# One color per copper layer, top first: the light chart colors of the Interface
# Design Guide 8.1 in their order, then tints of the first and the fourth.
LAYER_COLORS = ["#0B5CAD", "#3F3F3F", "#B58F00", "#1A7F37", "#C9302C", "#8A8A8A", "#6D9DCE", "#76B287"]
INK = "#3F3F3F"
INK_SOFT = "#6D6D6D"
BOARD_FILL = "#ecebe6"
EDGE = "#8a8880"
PAD = "#b9b7ae"


def layer_name(index: int, count: int) -> str:
    if index == 0:
        return "F.Cu"
    if index == count - 1:
        return "B.Cu"
    return f"In{index}.Cu"


def _polygon_patch(poly, **kw) -> PathPatch:
    verts, codes = [], []
    for ring in [poly.exterior, *poly.interiors]:
        pts = np.asarray(ring.coords)
        verts.extend(pts)
        codes.extend([MplPath.MOVETO] + [MplPath.LINETO] * (len(pts) - 2) + [MplPath.CLOSEPOLY])
    return PathPatch(MplPath(verts, codes), **kw)


def _draw(ax, lay: Layout, view: tuple[float, float, float, float], labels: bool) -> None:
    x0, x1, y0, y1 = view
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_color("#d6d4cc")
    polys = getattr(lay.material, "geoms", [lay.material])
    for poly in polys:
        ax.add_patch(_polygon_patch(poly, facecolor=BOARD_FILL, edgecolor=EDGE, linewidth=0.8, zorder=1))
    for h in lay.board.holes:
        ax.add_patch(Circle((h.x, h.y), h.pad / 2, facecolor=PAD, edgecolor="none", zorder=2))
        ax.add_patch(Circle((h.x, h.y), h.drill / 2, facecolor="white", edgecolor=EDGE, linewidth=0.6, zorder=2))
    for k in lay.keepouts:
        ax.add_patch(
            _polygon_patch(k, facecolor="none", edgecolor=INK_SOFT, linewidth=0.8, linestyle=(0, (3, 2)), zorder=2)
        )

    ax.figure.canvas.draw()
    box = ax.get_window_extent()
    points_per_mm = box.height / (y1 - y0) * 72.0 / ax.figure.dpi
    width = max(lay.cfg.coil.track_width * points_per_mm, 0.25)
    count = len(lay.paths)
    for i in reversed(range(count)):
        ax.add_collection(
            LineCollection(
                [lay.paths[i]],
                colors=LAYER_COLORS[i % len(LAYER_COLORS)],
                linewidths=width,
                capstyle="round",
                joinstyle="round",
                zorder=3 + (count - i),
            )
        )
    for v in lay.vias:
        ax.add_patch(Circle((v.x, v.y), lay.cfg.via.diameter / 2, facecolor=INK, edgecolor="none", zorder=20))
        ax.add_patch(Circle((v.x, v.y), lay.cfg.via.drill / 2, facecolor="white", edgecolor="none", zorder=21))
    for name, (fx, fy) in lay.feeds.items():
        if name not in lay.pads:  # coil end without a pad
            ax.add_patch(Circle((fx, fy), 0.35, facecolor="white", edgecolor=INK, linewidth=1.0, zorder=22))
            if labels and x0 <= fx <= x1 and y0 <= fy <= y1:
                ax.annotate(name, (fx, fy), xytext=(6, 5), textcoords="offset points", fontsize=8, color=INK, zorder=30)
    tab_pad = {t.name: t.pad_diameter for t in lay.cfg.tabs}
    for name, (px, py) in lay.pads.items():
        term = lay.cfg.mtq_a if name == MTQ_A else lay.cfg.mtq_b
        d = tab_pad.get(term.tab, 1.5)
        ax.add_patch(Circle((px, py), d / 2, facecolor="white", edgecolor=INK, linewidth=1.0, zorder=22))
        if labels and x0 <= px <= x1 and y0 <= py <= y1:
            ax.annotate(
                name,
                (px, py + d / 2),
                xytext=(0, 4),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=8,
                color=INK,
                zorder=30,
            )


def render(lay: Layout, res: Result | None, out: str | Path, dpi: int = 200) -> Path:
    out = Path(out)
    bx0, by0, bx1, by1 = lay.board.outline.bounds
    pad = 3.0
    full = (bx0 - pad, bx1 + pad, by0 - pad, by1 + pad)
    aspect = (full[3] - full[2]) / (full[1] - full[0])
    fig_h = 9.0
    main_w = fig_h / aspect
    fig = plt.figure(figsize=(main_w + 6.2, fig_h + 1.1), facecolor="white")
    grid = fig.add_gridspec(
        2, 2, width_ratios=[main_w, 6.0], left=0.03, right=0.98, top=0.88, bottom=0.06, wspace=0.08, hspace=0.12
    )
    ax_full = fig.add_subplot(grid[:, 0])
    ax_a = fig.add_subplot(grid[0, 1])
    ax_b = fig.add_subplot(grid[1, 1])
    _draw(ax_full, lay, full, labels=False)

    half_w, half_h = 12.0, 7.5
    if lay.feeds:
        fx, fy = lay.feeds[MTQ_A]
        cy = fy + (lay.vias[0].y - fy) / 2 if lay.vias else fy
        cx = np.clip(fx, bx0 + half_w - 2, bx1 - half_w + 2)
    else:
        cx, cy = bx0 + half_w, 0.0
    view_a = (cx - half_w, cx + half_w, cy - half_h, cy + half_h)
    if lay.board.holes:
        h = min(lay.board.holes, key=lambda h: (abs(h.y), h.x))
        view_b = (h.x - half_w, h.x + half_w, h.y - half_h, h.y + half_h)
    else:
        view_b = (bx0 - 2, bx0 - 2 + 2 * half_w, by1 + 2 - 2 * half_h, by1 + 2)
    _draw(ax_a, lay, view_a, labels=True)
    _draw(ax_b, lay, view_b, labels=True)
    ax_a.set_title("MTQ_A Terminal, Vias and Jogs", fontsize=9, color=INK_SOFT, loc="left")
    ax_b.set_title("Turns Around a Mounting Hole", fontsize=9, color=INK_SOFT, loc="left")
    for view in (view_a, view_b):
        ax_full.plot(
            [view[0], view[1], view[1], view[0], view[0]],
            [view[2], view[2], view[3], view[3], view[2]],
            color=INK_SOFT,
            linewidth=0.7,
            zorder=40,
        )

    count = len(lay.paths)
    handles = [
        Line2D(
            [0], [0], color=LAYER_COLORS[i % len(LAYER_COLORS)], linewidth=3, label=f"L{i + 1} {layer_name(i, count)}"
        )
        for i in range(count)
    ]
    if handles:
        fig.legend(
            handles=handles,
            loc="upper right",
            bbox_to_anchor=(0.98, 0.955),
            ncol=min(count, 8),
            frameon=False,
            fontsize=8,
            labelcolor=INK,
        )

    c = lay.cfg.coil
    fig.text(0.03, 0.955, lay.board.name, fontsize=12, color=INK, weight="bold", va="center")
    line = (
        f"{c.layers} layers · {lay.turns_per_layer} turns per layer · "
        f"track {c.track_width:g} mm · spacing {c.track_spacing:g} mm"
    )
    if res and res.resistance_ohm:
        line += (
            f"   |   {res.resistance_ohm:.1f} Ω · {res.current_a * 1e3:.1f} mA · "
            f"{res.dipole_am2:.4f} A·m² · {res.power_w * 1e3:.0f} mW at {lay.cfg.drive.voltage:g} V"
        )
    fig.text(0.03, 0.915, line, fontsize=9, color=INK_SOFT, va="center")
    fig.text(
        0.03,
        0.02,
        "Front view, long axis up. Upper layers hide the ones below where they overlap.",
        fontsize=7.5,
        color=INK_SOFT,
    )
    fig.savefig(out, dpi=dpi)
    plt.close(fig)
    return out


def plot_sweep(
    rows: list[dict], x_key: str, metric: str, series_key: str | None, out: str | Path, dpi: int = 160
) -> Path:
    out = Path(out)
    fig, ax = plt.subplots(figsize=(7.2, 4.2), facecolor="white")
    groups: dict = {}
    for row in rows:
        groups.setdefault(row[series_key] if series_key else None, []).append(row)
    if len(groups) > len(LAYER_COLORS):
        raise ValueError(f"at most {len(LAYER_COLORS)} series in one plot – narrow the second --vary")
    for i, (label, items) in enumerate(groups.items()):
        items = sorted(items, key=lambda r: r[x_key])
        ax.plot(
            [r[x_key] for r in items],
            [r[metric] * figure_scale(metric) for r in items],
            color=LAYER_COLORS[i],
            linewidth=2,
            marker="o",
            markersize=5,
            markeredgecolor="white",
            markeredgewidth=1,
            label=None
            if label is None
            else f"{setting_label(series_key)}: {label:g}"
            if isinstance(label, (int, float))
            else str(label),
        )
    ax.set_xlabel(setting_label(x_key), color=INK_SOFT, fontsize=9)
    ax.set_ylabel(figure_label(metric), color=INK_SOFT, fontsize=9)
    title = f"{figure_label(metric).split(' (')[0]} Against {setting_label(x_key).split(' (')[0]}"
    ax.set_title(title, fontsize=10, color=INK, loc="left")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#c9c7be")
    ax.tick_params(colors=INK_SOFT, labelsize=8)
    ax.set_ylim(bottom=0)
    if series_key:
        ax.legend(frameon=False, fontsize=8, labelcolor=INK)
    fig.tight_layout()
    fig.savefig(out, dpi=dpi)
    plt.close(fig)
    return out

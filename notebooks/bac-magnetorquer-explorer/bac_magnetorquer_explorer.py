# SPDX-License-Identifier: MIT
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "marimo>=0.14",
#     "altair>=5.4",
#     "pandas>=2.0",
#     "pyarrow>=15.0",
#     "bac-magnetorquer-coil>=0.3",
# ]
#
# [tool.uv.sources]
# bac-magnetorquer-coil = { path = "../../tools/bac-magnetorquer-coil", editable = true }
# ///

import marimo

__generated_with = "0.25.0"
app = marimo.App(width="medium")


@app.cell
def _(mo):
    mo.vstack(
        [
            mo.md("""
    # BAC Magnetorquer Explorer

    Lay out a magnetorquer coil in the copper of a side panel and see what it does.
    Set the track, the layers, the margins and the drive in the panel: the layout is
    rebuilt around the mounting holes, and the turns, the resistance, the dipole
    moment and the power follow. Settings load from and save to the TOML file that
    the command line of [bac-magnetorquer-coil](https://github.com/buildacubesat/bac-utils/tree/main/tools/bac-magnetorquer-coil)
    reads with `--config`.

    Compare the dipole moment at the hot end of the temperature range with the
    target, and layouts with each other by the dipole moment per √watt. The sweep
    chart shows how one setting moves one figure while the others stay.

    This tool runs locally from [bac-utils](https://github.com/buildacubesat/bac-utils)
    (`notebooks/bac-magnetorquer-explorer`). It belongs to the
    [Build a CubeSat](https://buildacubesat.space) project; its siblings that run in the
    browser are the [Link Budget](https://bac.page/molab-link-budget-app),
    [Optical Payload](https://bac.page/molab-optical-pld-app),
    [Power Budget](https://bac.page/molab-power-budget-app) and
    [Orbital Lifetime](https://bac.page/molab-orbital-lifetime-app) tools.
    """),
            mo.callout(
                mo.md(
                    "Every figure comes from a model of the copper; nothing has been measured on a "
                    "board yet. The target dipole moment is a placeholder until the attitude control "
                    "sets a requirement."
                ),
                kind="warn",
                title="Planning Estimates Only",
            ),
        ]
    )


@app.cell
def _(mo):
    mo.md("""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Nunito+Sans:opsz,wght@6..12,400;6..12,500;6..12,600;6..12,700&display=swap');
    @import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600;700&display=swap');

    /* Written by bac-design-tokens from tokens.json – change the tokens, not this cell. */
    :root {
      --text:       #3F3F3F;
      --bg:         #F9F9F9;
      --text-muted: #6D6D6D;
    }

    /* Track marimo's own light/dark setting rather than the operating system.
       marimo sets color-scheme from that setting and light-dark() follows it. */
    :root {
      --text: light-dark(#3F3F3F, #E5E5E5);
      --bg:   light-dark(#F9F9F9, #1F1E1D);
      --text-muted: light-dark(#6D6D6D, #A9A8A6);
    }

    h1, h2, h3, h4 {
      font-family: 'Nunito Sans', system-ui, sans-serif;
      font-weight: 500;
      color: var(--text);
    }

    body, p, li, .prose {
      font-family: 'Nunito Sans', system-ui, sans-serif;
      color: var(--text);
    }

    code, pre, kbd {
      font-family: 'IBM Plex Mono', ui-monospace, monospace;
      font-variant-numeric: tabular-nums;
    }

    .marimo-callout { border-radius: 10px; }

    /* marimo styles markdown headings through --heading-font with a selector
       more specific than the rule above, which would leave them in its serif. */
    :root { --heading-font: 'Nunito Sans', system-ui, sans-serif; }
    </style>
    """)


@app.cell
def _():
    import datetime as dt
    import tempfile
    import tomllib
    from pathlib import Path

    import altair as alt
    import marimo as mo
    import pandas as pd
    from bac_magnetorquer_coil import __version__ as COIL_VERSION
    from bac_magnetorquer_coil import (
        build_layout,
        config_from_dict,
        evaluate,
        load_board,
    )
    from bac_magnetorquer_coil.board import presets
    from bac_magnetorquer_coil.config import to_toml
    from bac_magnetorquer_coil.geometry import clearances
    from bac_magnetorquer_coil.labels import FIGURES, figure_label, figure_scale, setting_label
    from bac_magnetorquer_coil.render import render
    from bac_magnetorquer_coil.sweep import run as run_sweep

    return (
        COIL_VERSION,
        FIGURES,
        Path,
        alt,
        build_layout,
        clearances,
        config_from_dict,
        dt,
        evaluate,
        figure_label,
        figure_scale,
        load_board,
        mo,
        pd,
        presets,
        render,
        run_sweep,
        setting_label,
        tempfile,
        to_toml,
        tomllib,
    )


@app.cell
def _():
    TOOL_VERSION = "0.1.0"
    # The tables of the settings file; everything else in a loaded file is ignored.
    TABLES = ("board", "tabs", "keepouts", "coil", "via", "mtq_a", "mtq_b", "drive", "environment", "fab")
    # Swept settings: start, stop and step of the chart.
    SWEEPS = {
        "coil.track_width": (0.10, 0.60, 0.05),
        "coil.track_spacing": (0.10, 0.40, 0.05),
        "coil.layers": (2, 8, 2),
        "coil.margin_outer": (0.6, 3.0, 0.4),
        "drive.voltage": (2.0, 12.0, 1.0),
        "environment.temp_c": (-40, 85, 25),
    }
    return SWEEPS, TABLES, TOOL_VERSION


@app.cell
def _(mo):
    # Settings loader. Separate from the parse cell because a cell cannot read a UI
    # element it defines.
    ui_profile = mo.ui.file(kind="button", filetypes=[".toml"], label="Load Settings (.toml)")
    return (ui_profile,)


@app.cell
def _(TABLES, config_from_dict, tomllib, ui_profile):
    # The loaded file over the tool's defaults. A file that cannot be used leaves the
    # defaults in place and says why.
    _raw = ui_profile.contents()
    profile_name = ""
    profile_error = ""
    profile_ignored = []
    BASE = config_from_dict({})
    if _raw:
        try:
            _doc = tomllib.loads(_raw.decode("utf-8"))
            _known = {_k: _v for _k, _v in _doc.items() if _k in TABLES}
            profile_ignored = [_k for _k in _doc if _k not in TABLES and _k not in ("name", "tool", "tool_version")]
            BASE = config_from_dict(_known)
            profile_name = str(_doc.get("name") or ui_profile.name() or "unnamed")
        except Exception as _e:  # a bad file must not take the notebook down
            profile_error = f"{type(_e).__name__}: {_e}"
    return BASE, profile_error, profile_ignored, profile_name


@app.cell
def _(BASE, FIGURES, SWEEPS, figure_label, mo, presets, setting_label):
    # The control panel. A value outside a control's range is clamped to it, and the
    # status line under the loader names it.
    clamped = []

    def _start(key, value, kw):
        _v = min(max(float(value), kw["start"]), kw["stop"])
        if _v != float(value):
            clamped.append(f"{key} = {value:g}, now {_v:g}")
        return int(round(_v)) if float(kw["step"]).is_integer() else _v

    def S(key, value, **kw):
        return mo.ui.slider(value=_start(key, value, kw), show_value=True, **kw)

    def _choice(label, value, options):
        """A dropdown that also offers the loaded value when it is not one of the usual ones."""
        _all = dict(options)
        if value not in _all.values():
            _all[f"{value:g} µm" if isinstance(value, float) else str(value)] = value
        return mo.ui.dropdown(_all, value=next(_k for _k, _v in _all.items() if _v == value), label=label)

    _c, _d, _tabs = BASE.coil, BASE.drive, BASE.tabs
    _copper = {"18 µm": 18.0, "35 µm": 35.0, "70 µm": 70.0}

    ui_board = _choice("Board", BASE.board.file or BASE.board.preset, {_p: _p for _p in presets()})
    ui_track_width = S("coil.track_width", _c.track_width, start=0.10, stop=1.00, step=0.01, label="Track Width (mm)")
    ui_track_spacing = S(
        "coil.track_spacing", _c.track_spacing, start=0.10, stop=0.50, step=0.01, label="Track Spacing (mm)"
    )
    ui_layers = S("coil.layers", _c.layers, start=1, stop=8, step=1, label="Layers")
    ui_copper_outer = _choice("Outer Copper", float(_c.copper_outer_um), _copper)
    ui_copper_inner = _choice("Inner Copper", float(_c.copper_inner_um), _copper)
    ui_max_turns = S(
        "coil.max_turns", _c.max_turns, start=0, stop=60, step=1, label="Turns per Layer, Limit (0 = None)"
    )
    ui_pack = mo.ui.radio(
        {"board edge": "outer", "aperture": "inner"},
        value="board edge" if _c.pack == "outer" else "aperture",
        label="Pack Turns Toward",
        inline=True,
    )
    ui_direction = mo.ui.radio(["ccw", "cw"], value=_c.direction, label="Current Sense", inline=True)

    ui_margin_outer = S(
        "coil.margin_outer", _c.margin_outer, start=0.3, stop=5.0, step=0.1, label="Margin to Board Edge (mm)"
    )
    ui_margin_inner = S(
        "coil.margin_inner", _c.margin_inner, start=0.3, stop=5.0, step=0.1, label="Margin to Aperture (mm)"
    )
    ui_hole_clearance = S(
        "coil.hole_clearance", _c.hole_clearance, start=0.1, stop=2.0, step=0.05, label="Clearance to Hole Pads (mm)"
    )
    ui_corner_radius = S(
        "coil.corner_radius", _c.corner_radius, start=0.3, stop=5.0, step=0.1, label="Corner Radius (mm)"
    )
    ui_jog_length = S("coil.jog_length", _c.jog_length, start=1.0, stop=8.0, step=0.5, label="Jog Length (mm)")

    ui_tab_along = mo.ui.dictionary(
        {
            _t.name: S(
                f"tabs.{_t.name}.along",
                _t.along,
                start=-150.0,
                stop=150.0,
                step=0.1,
                label=f"Tab {_t.name.upper()} ({_t.edge.capitalize()}) Position (mm)",
            )
            for _t in _tabs
        }
    )
    _first = _tabs[0] if _tabs else None
    ui_tab_width = S(
        "tabs.width", _first.width if _first else 8.0, start=3.0, stop=20.0, step=0.5, label="Tab Width (mm)"
    )
    ui_tab_depth = S(
        "tabs.depth", _first.depth if _first else 4.0, start=2.0, stop=10.0, step=0.5, label="Tab Depth (mm)"
    )
    _names = {_t.name: _t.name for _t in _tabs}
    ui_mtq_a = mo.ui.dropdown(_names | {"none": ""}, value=BASE.mtq_a.tab or "none", label="MTQ_A on Tab")
    ui_mtq_b = mo.ui.dropdown(
        _names | {"next to MTQ_A": ""}, value=BASE.mtq_b.tab or "next to MTQ_A", label="MTQ_B on Tab"
    )

    ui_voltage = S("drive.voltage", _d.voltage, start=1.8, stop=12.0, step=0.1, label="Supply Voltage (V)")
    ui_driver_resistance = S(
        "drive.driver_resistance", _d.driver_resistance, start=0.0, stop=5.0, step=0.1, label="Driver Resistance (Ω)"
    )
    ui_target = S(
        "drive.target_dipole", _d.target_dipole, start=0.0, stop=0.5, step=0.01, label="Target Dipole Moment (A·m²)"
    )
    ui_temp = S("environment.temp_c", BASE.environment.temp_c, start=-40, stop=85, step=5, label="Temperature (°C)")

    ui_sweep = mo.ui.dropdown(
        {setting_label(_k): _k for _k in SWEEPS}, value=setting_label("coil.track_width"), label="Swept Setting"
    )
    ui_metric = mo.ui.dropdown(
        {figure_label(_k): _k for _k in FIGURES}, value=figure_label("dipole_hot_am2"), label="Figure"
    )
    ui_sidebar = mo.ui.switch(value=False, label="Controls in a Sidebar")
    return (
        clamped,
        ui_board,
        ui_copper_inner,
        ui_copper_outer,
        ui_corner_radius,
        ui_direction,
        ui_driver_resistance,
        ui_hole_clearance,
        ui_jog_length,
        ui_layers,
        ui_margin_inner,
        ui_margin_outer,
        ui_max_turns,
        ui_metric,
        ui_mtq_a,
        ui_mtq_b,
        ui_pack,
        ui_sidebar,
        ui_sweep,
        ui_tab_along,
        ui_tab_depth,
        ui_tab_width,
        ui_target,
        ui_temp,
        ui_track_spacing,
        ui_track_width,
        ui_voltage,
    )


@app.cell
def _(clamped, mo, profile_error, profile_ignored, profile_name, ui_profile):
    if profile_error:
        _status = mo.callout(
            mo.md(f"The defaults are unchanged. {profile_error}"), kind="warn", title="Settings Not Loaded"
        )
    else:
        _lines = [
            f"Settings loaded: **{profile_name}**."
            if profile_name
            else "No file loaded – the tool's own defaults are in use, the XY 2U side panel at 5 V."
        ]
        if profile_ignored:
            _lines.append(
                "Ignored, because this tool does not use them: " + ", ".join(f"`{_k}`" for _k in profile_ignored) + "."
            )
        if clamped:
            _lines.append("Outside the range of their control and clamped to it: " + "; ".join(clamped) + ".")
        _status = mo.md(" ".join(_lines))
    profile_block = mo.vstack([ui_profile, _status])
    return (profile_block,)


@app.cell
def _(
    mo,
    ui_board,
    ui_copper_inner,
    ui_copper_outer,
    ui_corner_radius,
    ui_direction,
    ui_driver_resistance,
    ui_hole_clearance,
    ui_jog_length,
    ui_layers,
    ui_margin_inner,
    ui_margin_outer,
    ui_max_turns,
    ui_metric,
    ui_mtq_a,
    ui_mtq_b,
    ui_pack,
    ui_sweep,
    ui_tab_along,
    ui_tab_depth,
    ui_tab_width,
    ui_target,
    ui_temp,
    ui_track_spacing,
    ui_track_width,
    ui_voltage,
):
    # Two columns in the flow, one in the sidebar.
    _coil = mo.vstack(
        [
            mo.md("**Coil**"),
            mo.md("Turns fill the space between the margins unless a limit is set."),
            ui_board,
            ui_track_width,
            ui_track_spacing,
            ui_layers,
            ui_copper_outer,
            ui_copper_inner,
            ui_max_turns,
            ui_pack,
            ui_direction,
        ]
    )
    _drive = mo.vstack(
        [
            mo.md("**Drive**"),
            mo.md("The target is judged at the hot end of the range, where the coil is weakest."),
            ui_voltage,
            ui_driver_resistance,
            ui_target,
            ui_temp,
            mo.md("**Sweep Chart**"),
            mo.md("One setting is varied, the rest stay as set."),
            ui_sweep,
            ui_metric,
        ]
    )
    _more = mo.accordion(
        {
            "Margins and Bends": mo.vstack(
                [ui_margin_outer, ui_margin_inner, ui_hole_clearance, ui_corner_radius, ui_jog_length]
            ),
            "Tabs and Terminals": mo.vstack(
                [*(ui_tab_along[_k] for _k in ui_tab_along.value), ui_tab_width, ui_tab_depth, ui_mtq_a, ui_mtq_b]
            ),
        }
    )
    knobs_wide = mo.vstack([mo.hstack([_coil, _drive], justify="start", gap=2, wrap=True, widths="equal"), _more])
    knobs_tall = mo.vstack([_coil, _drive, _more])
    return knobs_tall, knobs_wide


@app.cell
def _(knobs_tall, mo, ui_sidebar):
    # mo.sidebar has to be the last expression of its own cell.
    mo.sidebar([mo.md("### Control Panel"), knobs_tall], width="360px") if ui_sidebar.value else None


@app.cell
def _(knobs_wide, mo, profile_block, ui_sidebar):
    mo.vstack(
        [
            mo.md("## Control Panel"),
            profile_block,
            ui_sidebar,
            mo.md("The controls are in the sidebar. Turn this off to bring them back here.")
            if ui_sidebar.value
            else knobs_wide,
        ]
    )


@app.cell
def _(
    BASE,
    presets,
    ui_board,
    ui_copper_inner,
    ui_copper_outer,
    ui_corner_radius,
    ui_direction,
    ui_driver_resistance,
    ui_hole_clearance,
    ui_jog_length,
    ui_layers,
    ui_margin_inner,
    ui_margin_outer,
    ui_max_turns,
    ui_mtq_a,
    ui_mtq_b,
    ui_pack,
    ui_tab_along,
    ui_tab_depth,
    ui_tab_width,
    ui_target,
    ui_temp,
    ui_track_spacing,
    ui_track_width,
    ui_voltage,
):
    # The settings everything below uses: the loaded file with the panel over it. Tab
    # width and depth move together and only once their slider has been moved, so a
    # file with two different tabs stays as it is.
    _pairs = {
        "coil.track_width": ui_track_width.value,
        "coil.track_spacing": ui_track_spacing.value,
        "coil.layers": ui_layers.value,
        "coil.copper_outer_um": ui_copper_outer.value,
        "coil.copper_inner_um": ui_copper_inner.value,
        "coil.max_turns": ui_max_turns.value,
        "coil.pack": ui_pack.value,
        "coil.direction": ui_direction.value,
        "coil.margin_outer": ui_margin_outer.value,
        "coil.margin_inner": ui_margin_inner.value,
        "coil.hole_clearance": ui_hole_clearance.value,
        "coil.corner_radius": ui_corner_radius.value,
        "coil.jog_length": ui_jog_length.value,
        "mtq_a.tab": ui_mtq_a.value,
        "mtq_b.tab": ui_mtq_b.value,
        "drive.voltage": ui_voltage.value,
        "drive.driver_resistance": ui_driver_resistance.value,
        "drive.target_dipole": ui_target.value,
        "environment.temp_c": ui_temp.value,
    }
    if ui_board.value in presets():
        _pairs |= {"board.preset": ui_board.value, "board.file": ""}
    for _i, _t in enumerate(BASE.tabs):
        _pairs[f"tabs.{_i}.along"] = ui_tab_along.value[_t.name]
        if ui_tab_width.value != BASE.tabs[0].width:
            _pairs[f"tabs.{_i}.width"] = ui_tab_width.value
        if ui_tab_depth.value != BASE.tabs[0].depth:
            _pairs |= {f"tabs.{_i}.depth": ui_tab_depth.value, f"tabs.{_i}.pad_inset": ui_tab_depth.value / 2}
    try:
        cfg = BASE.with_overrides(_pairs)
        cfg_error = ""
    except ValueError as _e:
        cfg = None
        cfg_error = str(_e)
    return cfg, cfg_error


@app.cell
def _(build_layout, cfg, cfg_error, evaluate, load_board, mo):
    lay = res = None
    _error = cfg_error
    if not _error:
        try:
            lay = build_layout(cfg, load_board(cfg.board.preset, cfg.board.file or None))
            res = evaluate(cfg, lay)
        except (OSError, ValueError) as _e:
            _error = str(_e)
    if not _error and not res.turns_per_layer:
        _error = "; ".join(res.warnings)
    mo.stop(
        bool(_error),
        mo.callout(mo.md(f"{_error[:1].upper()}{_error[1:]}."), kind="danger", title="No Coil With These Settings"),
    )
    return lay, res


@app.cell
def _(SWEEPS, cfg, figure_scale, mo, pd, run_sweep, ui_metric, ui_sweep):
    mo.stop(cfg is None)
    _start, _stop, _step = SWEEPS[ui_sweep.value]
    _values = [round(_start + _i * _step, 6) for _i in range(int(round((_stop - _start) / _step)) + 1)]
    try:
        _rows = run_sweep(cfg, [(ui_sweep.value, _values)])
        sweep_error = ""
    except ValueError as _e:
        _rows = []
        sweep_error = str(_e)
    sweep_table = pd.DataFrame(_rows)
    # Dotted names are nested fields to Vega-Lite, so the chart gets plain ones.
    sweep_points = pd.DataFrame(
        [
            {
                "x": _r[ui_sweep.value],
                "y": _r[ui_metric.value] * figure_scale(ui_metric.value),
                "turns": _r["turns_per_layer"],
            }
            for _r in _rows
            if _r["turns_per_layer"]
        ]
    )
    return sweep_error, sweep_points, sweep_table


@app.cell
def _(alt, mo):
    # Chart conventions from the Interface Design Guide §8: the shared chart colors,
    # dashed for targets, dotted for reference lines.

    # mo.app_meta().theme is marimo's setting, "light" when it is "system", so the
    # kernel cannot know the surface. Chart text, axis lines and ticks carry no
    # color here: marimo hands vega-embed its dark theme on a dark surface and
    # Vega's defaults apply on a light one. The palette is one set, the shared
    # chart colors of the design tokens, which read on a light and a dark surface. IS_DARK stays for what has no
    # theme default and therefore follows the explicit setting only: MUTED on
    # reference rules and their labels, and whatever this notebook keys to it.
    IS_DARK = mo.app_meta().theme == "dark"
    MUTED = "#A9A8A6" if IS_DARK else "#6D6D6D"
    FONT = "IBM Plex Mono, ui-monospace, monospace"
    PALETTE = ["#2E7ED8", "#7D7D7D", "#9D7800", "#0E903A", "#E4463E"]

    def rule_y(value, dashed):
        return (
            alt.Chart(alt.Data(values=[{"y": value}]))
            .mark_rule(strokeDash=[6, 4] if dashed else [2, 2], color=MUTED)
            .encode(y="y:Q")
        )

    def rule_x(value):
        return alt.Chart(alt.Data(values=[{"x": value}])).mark_rule(strokeDash=[2, 2], color=MUTED).encode(x="x:Q")

    def style_chart(chart):
        return (
            chart.configure(font=FONT, background="transparent")
            .configure_axis(grid=False)
            .configure_title(anchor="start", fontWeight="normal")
            .configure_view(strokeWidth=0)
        )

    def chart_title(text, *notes):
        """A short title with the reading notes as subtitle lines – Altair never wraps a title, so a long one is clipped."""
        return alt.Title(text, subtitle=list(notes), subtitleFontSize=11) if notes else text

    return PALETTE, chart_title, rule_x, rule_y, style_chart


@app.cell
def _(cfg, mo, res):
    def _stat(value, label, caption):
        return mo.stat(value=value, label=label, caption=caption, bordered=True)

    _env = cfg.environment
    mo.vstack(
        [
            mo.md("## Headline Numbers"),
            mo.hstack(
                [
                    _stat(f"{res.dipole_am2:.4f} A·m²", "Dipole Moment", f"at {_env.temp_c:g} °C"),
                    _stat(f"{res.dipole_hot_am2:.4f} A·m²", "Dipole Moment, Hot", f"at {_env.temp_max_c:g} °C"),
                    _stat(f"{res.power_w * 1e3:.0f} mW", "Power", "coil and driver, fully on"),
                ],
                widths="equal",
                gap=1,
            ),
            mo.hstack(
                [
                    _stat(f"{res.turns_per_layer} × {res.layers}", "Turns per Layer × Layers", res.stop_reason),
                    _stat(
                        f"{res.resistance_ohm:.1f} Ω",
                        "Resistance",
                        f"{res.current_a * 1e3:.1f} mA at {cfg.drive.voltage:g} V",
                    ),
                    _stat(
                        f"{res.dipole_per_sqrt_watt:.3f} A·m²/√W",
                        "Dipole Moment per √Watt",
                        "independent of the voltage",
                    ),
                ],
                widths="equal",
                gap=1,
            ),
        ]
    )


@app.cell
def _(cfg, mo, res):
    _env = cfg.environment
    _calls = []
    if res.dipole_target_am2:
        _share = f"{res.target_fraction_hot * 100:.0f} % of the {res.dipole_target_am2:g} A·m² target at {_env.temp_max_c:g} °C"
        if res.target_fraction_hot < 1:
            _calls.append(
                mo.callout(
                    mo.md(
                        f"The coil reaches {_share}. Wider tracks, thicker copper or a higher voltage raise it; more turns or layers do not, they lower the power."
                    ),
                    kind="warn",
                    title="Target Not Reached",
                )
            )
        elif not res.warnings:
            _calls.append(
                mo.callout(
                    mo.md(f"The coil reaches {_share}, and the layout has no warnings."),
                    kind="success",
                    title="Target Reached",
                )
            )
        else:
            _calls.append(mo.callout(mo.md(f"The coil reaches {_share}."), kind="info", title="Target Reached"))
    if res.warnings:
        _calls.append(
            mo.callout(
                mo.md(" ".join(f"{_w[:1].upper()}{_w[1:]}." for _w in res.warnings)),
                kind="warn",
                title="Layout Warnings",
            )
        )
    mo.vstack(_calls)


@app.cell
def _(Path, lay, mo, render, res, tempfile):
    with tempfile.TemporaryDirectory() as _tmp:
        drawing_png = render(lay, res, Path(_tmp) / "coil.png", dpi=110).read_bytes()
    mo.vstack([mo.md("## Layout"), mo.image(drawing_png, alt="Drawing of the coil layout on the board", rounded=True)])
    return (drawing_png,)


@app.cell
def _(
    PALETTE,
    alt,
    cfg,
    chart_title,
    figure_label,
    mo,
    rule_x,
    rule_y,
    setting_label,
    style_chart,
    sweep_error,
    sweep_points,
    ui_metric,
    ui_sweep,
):
    _x, _y = setting_label(ui_sweep.value), figure_label(ui_metric.value)
    if sweep_error or not len(sweep_points):
        _out = mo.md(f"The sweep has no result with these settings. {sweep_error}")
    else:
        _table, _key = ui_sweep.value.split(".")
        _now = getattr(getattr(cfg, _table), _key)
        _tip = [
            alt.Tooltip("x:Q", title=_x),
            alt.Tooltip("y:Q", title=_y, format=".4~g"),
            alt.Tooltip("turns:Q", title="Turns per Layer"),
        ]
        _enc = {
            "x": alt.X("x:Q", title=_x, scale=alt.Scale(zero=False, nice=False, padding=12)),
            "y": alt.Y("y:Q", title=_y, scale=alt.Scale(zero=True)),
        }
        _notes = ["Dotted is the present setting."]
        _chart = alt.Chart(sweep_points).mark_line(strokeWidth=2, color=PALETTE[0]).encode(**_enc) + alt.Chart(
            sweep_points
        ).mark_point(filled=True, size=70, opacity=1, color=PALETTE[0]).encode(**_enc, tooltip=_tip)
        if sweep_points["x"].min() <= _now <= sweep_points["x"].max():
            _chart = _chart + rule_x(_now)
        else:
            _notes = []
        if ui_metric.value in ("dipole_am2", "dipole_hot_am2", "dipole_cold_am2") and cfg.drive.target_dipole:
            _chart = _chart + rule_y(cfg.drive.target_dipole, True)
            _notes.append("Dashed is the target.")
        _title = f"{_y.split(' (')[0]} Against {_x.split(' (')[0]}"
        _out = style_chart(
            _chart.properties(
                title=chart_title(_title, " ".join(_notes)) if _notes else _title, width="container", height=320
            )
        )
    mo.vstack([mo.md("## Sweep"), _out])


@app.cell
def _(cfg, clearances, lay, mo, pd, res):
    _env = cfg.environment
    figures = pd.DataFrame(
        [
            ("Track Length", f"{res.track_length_m:.1f}", "m", ""),
            ("Enclosed Area", f"{res.area_m2:.3f}", "m²", "sum over all turns"),
            (
                "Resistance, Cold to Hot",
                f"{res.resistance_cold_ohm:.1f} – {res.resistance_hot_ohm:.1f}",
                "Ω",
                f"{_env.temp_min_c:g} to {_env.temp_max_c:g} °C",
            ),
            (
                "Dipole Moment, Hot to Cold",
                f"{res.dipole_hot_am2:.4f} – {res.dipole_cold_am2:.4f}",
                "A·m²",
                f"{_env.temp_max_c:g} to {_env.temp_min_c:g} °C",
            ),
            (
                "Power at Target",
                f"{res.power_at_target_w * 1e3:.0f}" if res.power_at_target_w else "–",
                "mW",
                "pulsed; – when out of reach",
            ),
            ("Current Density", f"{res.current_density_a_mm2:.1f}", "A/mm²", "in the thinnest layer"),
            ("Torque", f"{res.torque_unm:.2f}", "µN·m", f"in {_env.field_ut:g} µT, field at right angles"),
            ("Inductance", f"{res.inductance_mh:.2f}", "mH", "estimate"),
            ("Time Constant", f"{res.time_constant_ms * 1e3:.0f}", "µs", "L / R"),
            ("Temperature Rise", f"{res.temp_rise_k:.1f}", "K", f"radiation only, duty {cfg.drive.duty:g}"),
            ("Copper Mass", f"{res.copper_mass_g:.1f}", "g", "coil tracks only"),
            ("Vias", f"{res.vias}", "", f"{cfg.via.diameter:g} / {cfg.via.drill:g} mm"),
            (
                "Smallest Gap, Turn to Turn",
                f"{clearances(lay)['turn_to_turn']:.3f}",
                "mm",
                f"set to {cfg.coil.track_spacing:g} mm",
            ),
        ],
        columns=["Figure", "Value", "Unit", "Note"],
    )
    mo.vstack([mo.md("## Figures"), mo.ui.table(figures, selection=None, show_download=False, pagination=False)])
    return (figures,)


@app.cell
def _(
    ACKNOWLEDGMENT_MD,
    ASSUMPTIONS_MD,
    COIL_VERSION,
    TOOL_VERSION,
    cfg,
    drawing_png,
    dt,
    figures,
    mo,
    profile_name,
    res,
    sweep_table,
    to_toml,
):
    _now = dt.datetime.now(dt.timezone.utc)
    _name = profile_name or cfg.board.preset
    profile_toml = to_toml(cfg, {"name": _name, "tool": "bac_magnetorquer_explorer", "tool_version": TOOL_VERSION})
    _c = cfg.coil
    _head = [
        ("Turns per Layer", f"{res.turns_per_layer}", ""),
        ("Resistance", f"{res.resistance_ohm:.1f}", "Ω"),
        ("Current", f"{res.current_a * 1e3:.1f}", "mA"),
        ("Power", f"{res.power_w * 1e3:.0f}", "mW"),
        ("Dipole Moment", f"{res.dipole_am2:.4f}", "A·m²"),
        ("Share of Target, Hot", f"{res.target_fraction_hot * 100:.0f}", "%"),
        ("Dipole Moment per √Watt", f"{res.dipole_per_sqrt_watt:.3f}", "A·m²/√W"),
    ]
    _rows = _head + [(_r.Figure, _r.Value, _r.Unit) for _r in figures.itertuples()]
    report_md = "\n".join(
        [
            "# BAC Magnetorquer Explorer Report",
            "",
            f"Generated {_now:%Y-%m-%d %H:%M} UTC (Unix {int(_now.timestamp())}) with BAC Magnetorquer Explorer {TOOL_VERSION} on bac-magnetorquer-coil {COIL_VERSION}. Profile: {_name}.",
            "",
            f"{_c.layers} layers, track {_c.track_width:g} mm, spacing {_c.track_spacing:g} mm, copper {_c.copper_outer_um:g} µm outer and {_c.copper_inner_um:g} µm inner, {cfg.drive.voltage:g} V, {cfg.environment.temp_c:g} °C, target {cfg.drive.target_dipole:g} A·m².",
            "",
            "## Figures",
            "",
            "| Figure | Value | Unit |",
            "|---|---:|---|",
            *(f"| {_a} | {_b} | {_u} |" for _a, _b, _u in _rows),
            "",
            *(["## Layout Warnings", "", *(f"! {_w}" for _w in res.warnings), ""] if res.warnings else []),
            "## Settings",
            "",
            "```toml",
            profile_toml.rstrip(),
            "```",
            "",
            ASSUMPTIONS_MD.strip(),
            "",
            ACKNOWLEDGMENT_MD.strip(),
            "",
        ]
    )
    _stem = "bac-magnetorquer-explorer"
    mo.vstack(
        [
            mo.md("## Export"),
            mo.md(
                "The settings file loads here again and drives the command line: "
                "`bac-magnetorquer-coil --config <file> kicad` writes the KiCad preview board."
            ),
            mo.hstack(
                [
                    mo.download(
                        report_md.encode("utf-8"),
                        filename=f"{_stem}-report-{_now:%Y-%m-%d}.md",
                        mimetype="text/markdown",
                        label="Download Report (.md)",
                    ),
                    mo.download(
                        profile_toml.encode("utf-8"),
                        filename=f"{_stem}-profile-{_now:%Y-%m-%d}.toml",
                        mimetype="application/toml",
                        label="Download Settings (.toml)",
                    ),
                    mo.download(
                        sweep_table.to_csv(index=False).encode("utf-8"),
                        filename=f"{_stem}-sweep-{_now:%Y-%m-%d}.csv",
                        mimetype="text/csv",
                        label="Download Sweep (.csv)",
                    ),
                    mo.download(
                        drawing_png,
                        filename=f"{_stem}-layout-{_now:%Y-%m-%d}.png",
                        mimetype="image/png",
                        label="Download Drawing (.png)",
                    ),
                ],
                justify="start",
                gap=1,
                wrap=True,
            ),
        ]
    )


@app.cell
def _(mo):
    ASSUMPTIONS_MD = """
    ## Assumptions

    **Layout.** Turns are offset curves of the board edge or of the aperture. A mounting hole
    is passed on the free side until a turn would touch it; from there on the turns bend
    around it, so the narrowest section sets the turn count. The layers are wound in series,
    odd ones outward and even ones back inward.

    **Resistance.** Copper at 1.724e-8 Ω·m at 20 °C with 0.393 %/K, at nominal width and
    thickness. Etch tolerance and vias are not included.

    **Dipole Moment.** Current times enclosed area, integrated along the whole conductor. The
    current is the voltage over coil and driver resistance. At a fixed voltage the dipole
    moment follows the track width and the copper thickness; more turns or layers lower the
    power for the same moment.

    **Inductance.** One rectangular loop with the mean turn size and the mean geometric
    distance of the winding cross-section, times turns squared. It has not been checked
    against a field solver or a measurement.

    **Temperature Rise.** Radiation from the board area only, with no conduction into the
    structure: a rough upper bound for a board in vacuum.

    **Limitations.** The target dipole moment is a placeholder. No figure has been measured
    on a board, and the KiCad export is a preview, not a release file.

    The sibling tools are the Link Budget, Optical Payload, Power Budget and Orbital Lifetime
    notebooks. Source and issues: [bac-utils](https://github.com/buildacubesat/bac-utils).
    """.replace("\n    ", "\n")
    ACKNOWLEDGMENT_MD = """
    ## Acknowledgment

    Layout, figures and drawing come from the `bac-magnetorquer-coil` package in the same
    repository. Code MIT, text and figures CC BY-SA 4.0.
    """.replace("\n    ", "\n")
    mo.md(ASSUMPTIONS_MD + "\n" + ACKNOWLEDGMENT_MD)
    return ACKNOWLEDGMENT_MD, ASSUMPTIONS_MD


@app.cell
def _(mo):
    mo.md("""
    ## Revision History

    | Version | Date | Change |
    |---|---|---|
    | 0.1.0 | 2026-12-27 | First version of its own, on `bac-magnetorquer-coil` 0.3.0. It was `notebook.py` in that tool's folder in 0.1.0 and 0.2.0. New: the family's panel, sidebar and headline cards, the sweep chart, loading and saving the settings file, a report, and callouts for the target and the layout. |
    """)


if __name__ == "__main__":
    app.run()

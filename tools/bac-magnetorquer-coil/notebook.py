# SPDX-License-Identifier: MIT
import marimo

__generated_with = "0.26.1"
app = marimo.App(width="full")


@app.cell
def _():
    import tempfile
    from pathlib import Path

    import marimo as mo
    from bac_magnetorquer_coil import build_layout, evaluate, load_board, load_config
    from bac_magnetorquer_coil.board import presets
    from bac_magnetorquer_coil.render import render

    return Path, build_layout, evaluate, load_board, load_config, mo, presets, render, tempfile


@app.cell
def _(mo):
    mo.md(
        "# Magnetorquer Coil Explorer\n\n"
        "Move the sliders – the layout is rebuilt and the figures update. Lengths in mm, "
        "front view, long axis up. The same settings work in a TOML file with "
        "`bac-magnetorquer-coil --config file.toml report`."
    )
    return


@app.cell
def _(mo, presets):
    board = mo.ui.dropdown(presets(), value=presets()[0], label="Board")
    track_width = mo.ui.slider(0.10, 1.00, step=0.01, value=0.20, label="Track width", show_value=True)
    track_spacing = mo.ui.slider(0.10, 0.50, step=0.01, value=0.15, label="Track spacing", show_value=True)
    layers = mo.ui.slider(1, 8, step=1, value=4, label="Layers", show_value=True)
    copper_outer = mo.ui.dropdown({"18 µm": 18.0, "35 µm": 35.0, "70 µm": 70.0}, value="35 µm", label="Outer copper")
    copper_inner = mo.ui.dropdown({"18 µm": 18.0, "35 µm": 35.0, "70 µm": 70.0}, value="35 µm", label="Inner copper")
    margin_outer = mo.ui.slider(0.3, 5.0, step=0.1, value=1.2, label="Margin to board edge", show_value=True)
    margin_inner = mo.ui.slider(0.3, 5.0, step=0.1, value=1.2, label="Margin to aperture", show_value=True)
    hole_clearance = mo.ui.slider(0.1, 2.0, step=0.05, value=0.3, label="Clearance to hole pads", show_value=True)
    corner_radius = mo.ui.slider(0.3, 5.0, step=0.1, value=1.0, label="Corner radius", show_value=True)
    max_turns = mo.ui.slider(0, 60, step=1, value=0, label="Turns per layer (0 = max)", show_value=True)
    pack = mo.ui.dropdown(["outer", "inner"], value="outer", label="Pack turns toward")
    direction = mo.ui.dropdown(["ccw", "cw"], value="ccw", label="Current sense")
    jog_length = mo.ui.slider(1.0, 8.0, step=0.5, value=3.0, label="Jog length", show_value=True)
    return (
        board,
        copper_inner,
        copper_outer,
        corner_radius,
        direction,
        hole_clearance,
        jog_length,
        layers,
        margin_inner,
        margin_outer,
        max_turns,
        pack,
        track_spacing,
        track_width,
    )


@app.cell
def _(mo):
    tab_a_along = mo.ui.slider(-85.0, 85.0, step=0.1, value=15.8, label="Tab a (x−) position", show_value=True)
    tab_b_along = mo.ui.slider(-85.0, 85.0, step=0.1, value=15.8, label="Tab b (x+) position", show_value=True)
    tab_width = mo.ui.slider(3.0, 20.0, step=0.5, value=8.0, label="Tab width", show_value=True)
    tab_depth = mo.ui.slider(2.0, 10.0, step=0.5, value=4.0, label="Tab depth", show_value=True)
    mtq_a_tab = mo.ui.dropdown(["a", "b"], value="a", label="MTQ_A on tab")
    mtq_b_tab = mo.ui.dropdown({"a": "a", "b": "b", "next to MTQ_A": ""}, value="b", label="MTQ_B on tab")
    voltage = mo.ui.slider(1.8, 12.0, step=0.1, value=5.0, label="Supply voltage", show_value=True)
    target = mo.ui.slider(0.02, 0.5, step=0.01, value=0.1, label="Target dipole (A·m²)", show_value=True)
    driver_resistance = mo.ui.slider(0.0, 5.0, step=0.1, value=0.0, label="Driver resistance (Ω)", show_value=True)
    temp = mo.ui.slider(-40, 85, step=5, value=20, label="Temperature (°C)", show_value=True)
    return (
        driver_resistance,
        mtq_b_tab,
        mtq_a_tab,
        tab_a_along,
        tab_b_along,
        tab_depth,
        tab_width,
        target,
        temp,
        voltage,
    )


@app.cell
def _(
    board,
    copper_inner,
    copper_outer,
    corner_radius,
    direction,
    driver_resistance,
    mtq_b_tab,
    hole_clearance,
    jog_length,
    layers,
    load_config,
    margin_inner,
    margin_outer,
    max_turns,
    pack,
    mtq_a_tab,
    tab_a_along,
    tab_b_along,
    tab_depth,
    tab_width,
    target,
    temp,
    track_spacing,
    track_width,
    voltage,
):
    cfg = load_config(
        overrides={
            "board.preset": board.value,
            "coil.track_width": track_width.value,
            "coil.track_spacing": track_spacing.value,
            "coil.layers": layers.value,
            "coil.copper_outer_um": copper_outer.value,
            "coil.copper_inner_um": copper_inner.value,
            "coil.margin_outer": margin_outer.value,
            "coil.margin_inner": margin_inner.value,
            "coil.hole_clearance": hole_clearance.value,
            "coil.corner_radius": corner_radius.value,
            "coil.max_turns": max_turns.value,
            "coil.pack": pack.value,
            "coil.direction": direction.value,
            "coil.jog_length": jog_length.value,
            "tabs.a.along": tab_a_along.value,
            "tabs.b.along": tab_b_along.value,
            "tabs.a.width": tab_width.value,
            "tabs.b.width": tab_width.value,
            "tabs.a.depth": tab_depth.value,
            "tabs.b.depth": tab_depth.value,
            "tabs.a.pad_inset": tab_depth.value / 2,
            "tabs.b.pad_inset": tab_depth.value / 2,
            "mtq_a.tab": mtq_a_tab.value,
            "mtq_b.tab": mtq_b_tab.value,
            "drive.voltage": voltage.value,
            "drive.target_dipole": target.value,
            "drive.driver_resistance": driver_resistance.value,
            "environment.temp_c": float(temp.value),
        }
    )
    return (cfg,)


@app.cell
def _(Path, build_layout, cfg, evaluate, load_board, mo, render, tempfile):
    lay = build_layout(cfg, load_board(cfg.board.preset))
    res = evaluate(cfg, lay)
    with tempfile.TemporaryDirectory() as tmp:
        image = mo.image(render(lay, res, Path(tmp) / "coil.png", dpi=110).read_bytes())
    figures = mo.md(
        f"""
        | | |
        |---|---:|
        | Turns per layer | {res.turns_per_layer} |
        | Effective turns | {res.turns_effective:.1f} |
        | Resistance | {res.resistance_ohm:.1f} Ω |
        | Current | {res.current_a * 1e3:.1f} mA |
        | Power | {res.power_w * 1e3:.0f} mW |
        | **Dipole moment** | **{res.dipole_am2:.4f} A·m²** |
        | Dipole, hot to cold | {res.dipole_hot_am2:.4f} – {res.dipole_cold_am2:.4f} A·m² |
        | Share of the target, hot | {res.target_fraction_hot * 100:.0f} % |
        | Per √watt | {res.dipole_per_sqrt_watt:.3f} A·m²/√W |
        | Torque in {cfg.environment.field_ut:g} µT | {res.torque_unm:.2f} µN·m |
        | Track length | {res.track_length_m:.1f} m |
        | Inductance (estimate) | {res.inductance_mh:.2f} mH |
        | Temperature rise (rough) | {res.temp_rise_k:.1f} K |
        | Smallest copper gap | {res.min_gap_mm:.3f} mm |
        """
    )
    notes = mo.vstack([mo.callout(w, kind="warn") for w in res.warnings])
    return figures, image, notes


@app.cell
def _(
    board,
    copper_inner,
    copper_outer,
    corner_radius,
    direction,
    driver_resistance,
    figures,
    mtq_b_tab,
    hole_clearance,
    image,
    jog_length,
    layers,
    margin_inner,
    margin_outer,
    max_turns,
    mo,
    notes,
    pack,
    mtq_a_tab,
    tab_a_along,
    tab_b_along,
    tab_depth,
    tab_width,
    target,
    temp,
    track_spacing,
    track_width,
    voltage,
):
    controls = mo.vstack(
        [
            mo.md("**Coil**"),
            board,
            track_width,
            track_spacing,
            layers,
            copper_outer,
            copper_inner,
            max_turns,
            pack,
            direction,
            mo.md("**Margins**"),
            margin_outer,
            margin_inner,
            hole_clearance,
            corner_radius,
            jog_length,
            mo.md("**Tabs and Terminals**"),
            tab_a_along,
            tab_b_along,
            tab_width,
            tab_depth,
            mtq_a_tab,
            mtq_b_tab,
            mo.md("**Drive**"),
            voltage,
            target,
            driver_resistance,
            temp,
        ]
    )
    mo.hstack([controls, mo.vstack([figures, notes]), image], widths=[1.1, 1.1, 2.6], align="start")
    return


if __name__ == "__main__":
    app.run()

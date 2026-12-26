# SPDX-License-Identifier: MIT
"""bac-magnetorquer-coil – explore PCB magnetorquer coil layouts on a panel outline.

``report`` prints the turns that fit and the electrical and magnetic figures,
``render`` draws the layout, ``sweep`` varies one or two settings, ``kicad``
writes a stand-alone preview board, ``import-board`` reads an outline from a
``.kicad_pcb`` and ``boards`` lists the built-in outlines. The parameters come
from a TOML file (``--config``, before the subcommand) and from ``--set
key=value`` overrides; without a file the built-in defaults apply.

Exit codes: 0 done, 1 no turn fits or a file could not be read or written,
2 bad arguments or settings.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from rich.progress import Progress
from rich.table import Table

from bac_common import cli as bac_cli
from bac_common import ui
from bac_common.config import default_config_path, load_toml, write_config
from bac_common.errors import BacError, UsageError

from . import __version__
from .board import import_kicad, presets
from .config import Config, config_from_dict, parse_value
from .geometry import Layout, build_layout, clearances
from .model import Result, evaluate

TOOL = "bac-magnetorquer-coil"
EXAMPLE = Path(__file__).with_name("example.toml")

CLEARANCE_NAMES = {
    "turn_to_turn": "Turn to turn",
    "to_board_edge": "Copper to board edge",
    "to_aperture": "Copper to aperture",
    "to_hole_pad": "Copper to hole pad",
    "to_keepout": "Copper to keepout",
}


def main() -> None:
    bac_cli.run(_main)


def _main(argv: list[str], debug: bool) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.init:
        return cmd_init(args)
    if not args.command:
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except OSError as exc:
        raise BacError(str(exc)) from exc


def _overrides(pairs: list[str] | None) -> dict:
    out = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise UsageError(f"--set expects key=value, got '{pair}'")
        key, value = pair.split("=", 1)
        out[key.strip()] = parse_value(value)
    return out


def _load(args: argparse.Namespace) -> Config:
    path = Path(args.config).expanduser() if args.config else default_config_path(TOOL)
    data = load_toml(TOOL, args.config)
    try:
        return config_from_dict(data, path.parent if data else None, _overrides(args.set))
    except ValueError as exc:
        raise UsageError(str(exc)) from exc


def _build(cfg: Config) -> tuple[Layout, Result]:
    """Layout and figures; a setting the geometry cannot work with is a usage error."""
    try:
        lay = build_layout(cfg)
    except ValueError as exc:
        raise UsageError(str(exc)) from exc
    return lay, evaluate(cfg, lay)


def _report_table(cfg: Config, lay: Layout, res: Result) -> Table:
    c, d, env = cfg.coil, cfg.drive, cfg.environment
    table = Table(title=lay.board.name, title_justify="left", show_header=False, box=None, padding=(0, 2))
    table.add_column(style="dim")
    table.add_column(justify="right")
    table.add_column(style="dim")

    def section(name: str) -> None:
        table.add_row()
        table.add_row(f"[bold]{name}[/bold]", "", "")

    section("Geometry")
    table.add_row("Layers", f"{res.layers}", f"{c.copper_outer_um:g} µm outer, {c.copper_inner_um:g} µm inner")
    table.add_row("Turns per layer", f"{res.turns_per_layer}", res.stop_reason)
    table.add_row("Effective turns", f"{res.turns_effective:.1f}", "enclosed area / mean turn area")
    table.add_row(
        "Track / spacing", f"{c.track_width:g} / {c.track_spacing:g} mm", f"smallest gap found {res.min_gap_mm:.3f} mm"
    )
    table.add_row("Track length", f"{res.track_length_m:.2f} m", "")
    table.add_row("Enclosed area", f"{res.area_m2:.4f} m²", "sum over all turns")
    table.add_row("Vias", f"{res.vias}", f"{cfg.via.diameter:g} / {cfg.via.drill:g} mm")
    table.add_row("Copper mass", f"{res.copper_mass_g:.2f} g", "coil tracks only")
    section("Electrical")
    table.add_row("Resistance", f"{res.resistance_ohm:.2f} Ω", f"at {env.temp_c:g} °C")
    table.add_row(
        "Resistance range",
        f"{res.resistance_cold_ohm:.1f} – {res.resistance_hot_ohm:.1f} Ω",
        f"{env.temp_min_c:g} to {env.temp_max_c:g} °C",
    )
    limited = " (current limit)" if res.current_limited else ""
    table.add_row("Current", f"{res.current_a * 1e3:.1f} mA", f"at {d.voltage:g} V{limited}")
    table.add_row("Power", f"{res.power_w * 1e3:.1f} mW", "coil and driver, fully on")
    table.add_row("Current density", f"{res.current_density_a_mm2:.1f} A/mm²", "")
    table.add_row("Inductance", f"{res.inductance_mh:.2f} mH", "estimate, see README")
    table.add_row("Time constant", f"{res.time_constant_ms * 1e3:.0f} µs", "L / R")
    section("Magnetic")
    table.add_row("Dipole moment", f"[bold]{res.dipole_am2:.4f} A·m²[/bold]", f"at {env.temp_c:g} °C")
    table.add_row(
        "Dipole range",
        f"{res.dipole_hot_am2:.4f} – {res.dipole_cold_am2:.4f} A·m²",
        f"{env.temp_max_c:g} to {env.temp_min_c:g} °C",
    )
    if res.dipole_target_am2:
        table.add_row(
            "Target",
            f"{res.dipole_target_am2:.3f} A·m²",
            f"{res.target_fraction_hot * 100:.0f} % at {env.temp_max_c:g} °C, "
            f"{res.target_fraction * 100:.0f} % at {env.temp_c:g} °C",
        )
        if res.power_at_target_w:
            table.add_row("Power at target", f"{res.power_at_target_w * 1e3:.1f} mW", "pulsed down to the target")
    table.add_row("Per watt", f"{res.dipole_per_watt:.3f} A·m²/W", "")
    table.add_row("Per √watt", f"{res.dipole_per_sqrt_watt:.3f} A·m²/√W", "independent of the voltage")
    table.add_row("Torque", f"{res.torque_unm:.2f} µN·m", f"in {env.field_ut:g} µT, field at right angles")
    section("Thermal")
    table.add_row("Temperature rise", f"{res.temp_rise_k:.1f} K", f"radiation only, duty {d.duty:g}, rough")
    section("Clearances found")
    for key, value in clearances(lay).items():
        table.add_row(CLEARANCE_NAMES[key], f"{value:.3f} mm", "")
    return table


def _warn(res: Result) -> None:
    for message in res.warnings:
        ui.warn(ui.esc(message))


def cmd_report(args: argparse.Namespace) -> int:
    cfg = _load(args)
    lay, res = _build(cfg)
    if args.json:
        print(json.dumps({"config": cfg.to_dict(), "result": res.to_dict(), "clearances": clearances(lay)}, indent=2))
        return 0 if res.turns_per_layer else 1
    ui.console.print(_report_table(cfg, lay, res))
    ui.console.print()
    _warn(res)
    return 0 if res.turns_per_layer else 1


def cmd_render(args: argparse.Namespace) -> int:
    from .render import render

    cfg = _load(args)
    lay, res = _build(cfg)
    out = render(lay, res, args.output, dpi=args.dpi)
    ui.ok(f"Wrote {ui.path(out)}")
    _warn(res)
    return 0


def cmd_kicad(args: argparse.Namespace) -> int:
    from .kicad import export

    cfg = _load(args)
    lay, res = _build(cfg)
    _warn(res)
    if not lay.paths:
        return 1
    ui.ok(f"Wrote {ui.path(export(lay, args.output))}")
    return 0


def cmd_sweep(args: argparse.Namespace) -> int:
    from .sweep import parse_vary, run, write_csv

    cfg = _load(args)
    try:
        varies = [parse_vary(v) for v in args.vary]
    except ValueError as exc:
        raise UsageError(str(exc)) from exc
    if len(varies) > 2:
        raise UsageError("At most two --vary settings.")
    total = 1
    for _, values in varies:
        total *= len(values)
    with Progress(console=ui.err_console, transient=True) as progress:
        task = progress.add_task("Sweeping", total=total)
        try:
            rows = run(cfg, varies, progress=lambda: progress.advance(task))
        except ValueError as exc:
            raise UsageError(str(exc)) from exc

    columns = [
        ("turns_per_layer", "turns", "{:d}", 1),
        ("resistance_ohm", "Ω", "{:.1f}", 1.0),
        ("current_a", "mA", "{:.1f}", 1e3),
        ("power_w", "mW", "{:.1f}", 1e3),
        ("dipole_am2", "A·m²", "{:.4f}", 1.0),
        ("target_fraction_hot", "tgt %", "{:.0f}", 100.0),
        ("dipole_per_sqrt_watt", "A·m²/√W", "{:.3f}", 1.0),
        ("temp_rise_k", "ΔT K", "{:.1f}", 1.0),
        ("warnings", "warn", "{:d}", 1),
    ]
    table = Table(box=None, padding=(0, 1))
    for key, _ in varies:
        table.add_column(key.split(".")[-1], justify="right", no_wrap=True)
    for _, title, _, _ in columns:
        table.add_column(title, justify="right", no_wrap=True)
    for row in rows:
        cells = [f"{row[k]:g}" if isinstance(row[k], (int, float)) else str(row[k]) for k, _ in varies]
        cells += [fmt.format(row[key] * scale) for key, _, fmt, scale in columns]
        table.add_row(*cells)
    ui.console.print(table)
    if args.output:
        ui.ok(f"Wrote {ui.path(write_csv(rows, args.output))}")
    if args.plot:
        from .render import plot_sweep

        if args.metric not in rows[0]:
            raise UsageError(f"Unknown --metric '{args.metric}'.")
        series = varies[1][0] if len(varies) == 2 else None
        ui.ok(f"Wrote {ui.path(plot_sweep(rows, varies[0][0], args.metric, series, args.plot))}")
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    try:
        board = import_kicad(Path(args.board), name=args.name)
    except ValueError as exc:
        raise BacError(str(exc)) from exc
    Path(args.output).write_text(board.to_json(), encoding="utf-8")
    w, h = board.size
    ui.ok(
        f"Wrote {ui.path(args.output)}: {w:g} × {h:g} mm, {len(board.apertures)} aperture(s), "
        f"{len(board.holes)} mounting hole(s)"
    )
    return 0


def cmd_boards(args: argparse.Namespace) -> int:
    for name in presets():
        print(name)
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.config).expanduser() if args.config else default_config_path(TOOL)
    if write_config(target, EXAMPLE.read_text(encoding="utf-8")):
        ui.ok(f"Wrote {ui.path(target)}")
    else:
        ui.step(f"{ui.path(target)} exists – left unchanged")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = bac_cli.make_parser(
        TOOL,
        __version__,
        "Build a CubeSat – explore PCB magnetorquer coil layouts on a panel outline.",
        examples=[
            f"{TOOL} report --set coil.track_width=0.4 --set coil.layers=6",
            f"{TOOL} --config xy-2u.toml render -o coil.png",
            f"{TOOL} sweep --vary coil.track_width=0.2:0.6:0.1 --vary coil.layers=2,4,6",
            f"{TOOL} --config xy-2u.toml --init",
        ],
        dry_run=False,
        env_file=False,
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    def command(name: str, func, text: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=text, description=text, allow_abbrev=False)
        p.set_defaults(func=func)
        return p

    def overridable(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--set",
            action="append",
            metavar="KEY=VALUE",
            help="override one setting, e.g. coil.layers=6 or tabs.a.along=20",
        )

    p = command("report", cmd_report, "turns, resistance, current, dipole moment, power")
    overridable(p)
    p.add_argument("--json", action="store_true", help="machine-readable output")

    p = command("render", cmd_render, "draw the layout as PNG, SVG or PDF")
    overridable(p)
    p.add_argument("-o", "--output", default="coil.png", help="file to write (default: coil.png)")
    p.add_argument("--dpi", type=int, default=200, help="resolution of a PNG (default: 200)")

    p = command("sweep", cmd_sweep, "vary one or two settings and tabulate the results")
    overridable(p)
    p.add_argument(
        "--vary",
        action="append",
        required=True,
        metavar="KEY=A:B:STEP|V1,V2",
        help="setting and its values; twice for a grid",
    )
    p.add_argument("-o", "--output", help="write all figures as CSV")
    p.add_argument("--plot", help="write a line plot (PNG, SVG, PDF)")
    p.add_argument("--metric", default="dipole_am2", help="result column for the plot (default: dipole_am2)")

    p = command("kicad", cmd_kicad, "write a stand-alone KiCad preview board")
    overridable(p)
    p.add_argument("-o", "--output", default="coil-preview.kicad_pcb", help="file to write")

    p = command("import-board", cmd_import, "read Edge.Cuts and mounting holes from a .kicad_pcb")
    p.add_argument("board", help="the .kicad_pcb to read")
    p.add_argument("-o", "--output", required=True, help="board .json to write")
    p.add_argument("--name", help="board name (default: the title block's title)")

    command("boards", cmd_boards, "list the built-in board outlines")
    return parser

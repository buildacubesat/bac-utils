# SPDX-License-Identifier: MIT
"""bac-magnetorquer-coil – explore PCB magnetorquer coil layouts on a panel outline.

``report`` prints the turns that fit and the electrical and magnetic figures,
``render`` draws the layout, ``sweep`` varies one or two settings, ``kicad``
writes a stand-alone preview board, ``import-board`` reads an outline from a
``.kicad_pcb`` and ``boards`` lists the built-in outlines. The parameters come
from a TOML file (``--config``, before the subcommand) and from ``--set
key=value`` overrides; without a file the built-in defaults apply. ``--dry-run``
computes everything and writes no file.

Exit codes: 0 done, 1 no turn fits or a file could not be read or written,
2 bad arguments or settings.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from dataclasses import fields
from pathlib import Path

from bac_common import cli as bac_cli
from bac_common import ui
from bac_common.config import default_config_path, load_toml, write_config
from bac_common.errors import BacError, UsageError

from . import __version__
from .board import import_kicad, presets
from .config import Config, config_from_dict, parse_value
from .geometry import Layout, build_layout, clearances
from .labels import figure_scale
from .model import Result, evaluate

TOOL = "bac-magnetorquer-coil"
EXAMPLE = Path(__file__).with_name("example.toml")

CLEARANCE_NAMES = {
    "turn_to_turn": "Turn to Turn",
    "to_board_edge": "Copper to Board Edge",
    "to_aperture": "Copper to Aperture",
    "to_hole_pad": "Copper to Hole Pad",
    "to_keepout": "Copper to Keepout",
}


def main() -> None:
    bac_cli.run(_main)


def _main(argv: list[str], debug: bool) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.init:
        return cmd_init(args)
    if args.list:
        return cmd_boards(args)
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


def _report_table(cfg: Config, lay: Layout, res: Result) -> None:
    c, d, env = cfg.coil, cfg.drive, cfg.environment
    rows: list[tuple[str, str, str]] = []

    def section(name: str) -> None:
        if rows:
            rows.append(("", "", ""))
        rows.append((f"[bold]{name}[/]", "", ""))

    def row(name: str, value: str, note: str = "") -> None:
        rows.append((name, value, f"[dim]{ui.esc(note)}[/]" if note else ""))

    section("Geometry")
    row("Layers", f"{res.layers}", f"{c.copper_outer_um:g} µm outer, {c.copper_inner_um:g} µm inner")
    row("Turns per Layer", f"{res.turns_per_layer}", res.stop_reason)
    row("Effective Turns", f"{res.turns_effective:.1f}", "enclosed area / mean turn area")
    row("Track / Spacing", f"{c.track_width:g} / {c.track_spacing:g} mm", f"smallest gap {res.min_gap_mm:.3f} mm")
    row("Track Length", f"{res.track_length_m:.2f} m")
    row("Enclosed Area", f"{res.area_m2:.4f} m²", "sum over all turns")
    row("Vias", f"{res.vias}", f"{cfg.via.diameter:g} / {cfg.via.drill:g} mm")
    row("Copper Mass", f"{res.copper_mass_g:.2f} g", "coil tracks only")
    section("Electrical")
    row("Resistance", f"{res.resistance_ohm:.2f} Ω", f"at {env.temp_c:g} °C")
    row(
        "Resistance Range",
        f"{res.resistance_cold_ohm:.1f} – {res.resistance_hot_ohm:.1f} Ω",
        f"{env.temp_min_c:g} to {env.temp_max_c:g} °C",
    )
    limited = ", at the current limit" if res.current_limited else ""
    row("Current", f"{res.current_a * 1e3:.1f} mA", f"at {d.voltage:g} V{limited}")
    row("Power", f"{res.power_w * 1e3:.1f} mW", "coil and driver, fully on")
    row("Current Density", f"{res.current_density_a_mm2:.1f} A/mm²")
    row("Inductance", f"{res.inductance_mh:.2f} mH", "estimate, see README")
    row("Time Constant", f"{res.time_constant_ms * 1e3:.0f} µs", "L / R")
    section("Magnetic")
    row("Dipole Moment", f"[bold]{res.dipole_am2:.4f} A·m²[/]", f"at {env.temp_c:g} °C")
    row(
        "Dipole Range",
        f"{res.dipole_hot_am2:.4f} – {res.dipole_cold_am2:.4f} A·m²",
        f"{env.temp_max_c:g} to {env.temp_min_c:g} °C",
    )
    if res.dipole_target_am2:
        row(
            "Target",
            f"{res.dipole_target_am2:.3f} A·m²",
            f"{res.target_fraction_hot * 100:.0f} % at {env.temp_max_c:g} °C, "
            f"{res.target_fraction * 100:.0f} % at {env.temp_c:g} °C",
        )
        if res.power_at_target_w:
            row("Power at Target", f"{res.power_at_target_w * 1e3:.1f} mW", "pulsed down to the target")
    row("Per Watt", f"{res.dipole_per_watt:.3f} A·m²/W")
    row("Per √Watt", f"{res.dipole_per_sqrt_watt:.3f} A·m²/√W", "independent of the voltage")
    row("Torque", f"{res.torque_unm:.2f} µN·m", f"in {env.field_ut:g} µT at right angles")
    section("Thermal")
    row("Temperature Rise", f"{res.temp_rise_k:.1f} K", f"radiation only, duty {d.duty:g}")
    section("Clearances Found")
    for key, value in clearances(lay).items():
        row(CLEARANCE_NAMES[key], f"{value:.3f} mm")
    ui.table(ui.esc(lay.board.name), [("Figure", 0), ("Value", 0, "right"), ("Note", 1)], rows)


def _warn(res: Result) -> None:
    for message in res.warnings:
        ui.warn(ui.esc(message))


def _save(target: str | Path, write: Callable[[], object], dry_run: bool) -> int:
    """Write one output file and say so; a dry run only names it. Returns the number of files written."""
    out = Path(target)
    if dry_run:
        ui.step(f"Would {'replace' if out.exists() else 'write'} {ui.path(out)}")
        return 0
    verb = "Replaced" if out.exists() else "Wrote"
    with ui.spinner(f"Writing {ui.path(out)}"):
        write()
    ui.ok(f"{verb} {ui.path(out)}")
    return 1


def _result(res: Result, files: int | None = None, dry_run: bool = False) -> int:
    """Warnings and the closing summary; exit code 1 when no turn fits."""
    _warn(res)
    rows: list[tuple[str, int | str]] = [("Turns per Layer", res.turns_per_layer)]
    if res.dipole_target_am2:
        rows.append(("Target Reached, Hot", f"{res.target_fraction_hot * 100:.0f} %"))
    if files is not None:
        rows.append(("Files Written", files))
    rows.append(("Warnings", len(res.warnings)))
    ui.summary(rows, dry_run=dry_run)
    return 0 if res.turns_per_layer else 1


def cmd_report(args: argparse.Namespace) -> int:
    cfg = _load(args)
    if not args.json:
        ui.opening(TOOL, __version__, "Figures of one coil layout.")
    lay, res = _build(cfg)
    if args.json:
        print(json.dumps({"config": cfg.to_dict(), "result": res.to_dict(), "clearances": clearances(lay)}, indent=2))
        return 0 if res.turns_per_layer else 1
    if res.turns_per_layer:
        _report_table(cfg, lay, res)
    return _result(res)


def cmd_render(args: argparse.Namespace) -> int:
    from .render import render

    cfg = _load(args)
    ui.opening(TOOL, __version__, "Drawing one coil layout.")
    lay, res = _build(cfg)
    files = _save(args.output, lambda: render(lay, res, args.output, dpi=args.dpi), args.dry_run)
    return _result(res, files, args.dry_run)


def cmd_kicad(args: argparse.Namespace) -> int:
    from .kicad import export

    cfg = _load(args)
    ui.opening(TOOL, __version__, "Writing a KiCad preview board of one coil layout.")
    lay, res = _build(cfg)
    files = _save(args.output, lambda: export(lay, args.output), args.dry_run) if lay.paths else 0
    return _result(res, files, args.dry_run)


SWEEP_COLUMNS = [
    ("turns_per_layer", "Turns", "{:.0f}"),
    ("resistance_ohm", "Ω", "{:.1f}"),
    ("power_w", "mW", "{:.1f}"),
    ("dipole_am2", "A·m²", "{:.4f}"),
    ("target_fraction_hot", "Tgt %", "{:.0f}"),
    ("dipole_per_sqrt_watt", "A·m²/√W", "{:.3f}"),
]


def cmd_sweep(args: argparse.Namespace) -> int:
    from .sweep import parse_vary, run, write_csv

    cfg = _load(args)
    try:
        varies = [parse_vary(v) for v in args.vary]
    except ValueError as exc:
        raise UsageError(str(exc)) from exc
    if len(varies) > 2:
        raise UsageError("At most two --vary settings.")
    if args.metric not in {f.name for f in fields(Result)} - {"warnings", "stop_reason"}:
        raise UsageError(f"Unknown --metric '{args.metric}'.")
    total = 1
    for _, values in varies:
        total *= len(values)
    ui.opening(TOOL, __version__, f"Sweeping {' and '.join(ui.esc(key) for key, _ in varies)}, {total} layouts.")
    with ui.make_progress() as progress:
        task = progress.add_task("Sweeping", total=total)
        try:
            rows = run(cfg, varies, progress=lambda: progress.advance(task))
        except ValueError as exc:
            raise UsageError(str(exc)) from exc

    columns = [(ui.esc(key.split(".")[-1]), 1, "right") for key, _ in varies]
    columns += [(title, 0, "right") for _, title, _ in SWEEP_COLUMNS]
    cells = []
    for row in rows:
        line = [f"{row[k]:g}" if isinstance(row[k], (int, float)) else ui.esc(str(row[k])) for k, _ in varies]
        cells.append(line + [fmt.format(row[key] * figure_scale(key)) for key, _, fmt in SWEEP_COLUMNS])
    ui.table(None, columns, cells)

    files = 0
    if args.output:
        files += _save(args.output, lambda: write_csv(rows, args.output), args.dry_run)
    if args.plot:
        from .render import plot_sweep

        series = varies[1][0] if len(varies) == 2 else None
        files += _save(args.plot, lambda: plot_sweep(rows, varies[0][0], args.metric, series, args.plot), args.dry_run)
    ui.summary(
        [
            ("Layouts", len(rows)),
            ("With Warnings", sum(1 for r in rows if r["warnings"])),
            ("Files Written", files),
        ],
        dry_run=args.dry_run,
    )
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    ui.opening(TOOL, __version__, "Reading a board outline from KiCad.")
    try:
        board = import_kicad(Path(args.board), name=args.name)
    except ValueError as exc:
        raise BacError(str(exc)) from exc
    w, h = board.size
    ui.ok(f"Read {ui.path(args.board)}: {w:g} × {h:g} mm")
    files = _save(args.output, lambda: Path(args.output).write_text(board.to_json(), encoding="utf-8"), args.dry_run)
    ui.summary(
        [("Apertures", len(board.apertures)), ("Mounting Holes", len(board.holes)), ("Files Written", files)],
        dry_run=args.dry_run,
    )
    return 0


def cmd_boards(args: argparse.Namespace) -> int:
    for name in presets():
        print(name)
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.config).expanduser() if args.config else default_config_path(TOOL)
    if target.exists():
        ui.step(f"{ui.path(target)} exists – left unchanged")
    elif args.dry_run:
        ui.step(f"Would write {ui.path(target)}")
    else:
        write_config(target, EXAMPLE.read_text(encoding="utf-8"))
        ui.ok(f"Wrote {ui.path(target)}")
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
        ],
        list_help="list the built-in board outlines and exit",
        env_file=False,
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    def command(name: str, func, text: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=text, description=text, allow_abbrev=False)
        p.set_defaults(func=func)
        return p

    def writes(p: argparse.ArgumentParser) -> None:
        p.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS, help="compute, but write no file")

    def overridable(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--set",
            action="append",
            metavar="KEY=VALUE",
            help="override one setting; repeatable",
        )

    p = command("report", cmd_report, "turns, resistance, current, dipole moment, power")
    overridable(p)
    p.add_argument("--json", action="store_true", help="machine-readable output")

    p = command("render", cmd_render, "draw the layout as PNG, SVG or PDF")
    overridable(p)
    p.add_argument("-o", "--output", default="coil.png", help="file to write (default: coil.png)")
    p.add_argument("--dpi", type=int, default=200, help="resolution of a PNG (default: 200)")
    writes(p)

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
    p.add_argument("--metric", default="dipole_am2", help="plotted figure (default: dipole_am2)")
    writes(p)

    p = command("kicad", cmd_kicad, "write a stand-alone KiCad preview board")
    overridable(p)
    p.add_argument("-o", "--output", default="coil-preview.kicad_pcb", help="default: coil-preview.kicad_pcb")
    writes(p)

    p = command("import-board", cmd_import, "read Edge.Cuts and mounting holes from a .kicad_pcb")
    p.add_argument("board", help="the .kicad_pcb to read")
    p.add_argument("-o", "--output", required=True, help="board .json to write")
    p.add_argument("--name", help="board name (default: title block)")
    writes(p)

    command("boards", cmd_boards, "list the built-in board outlines")
    return parser

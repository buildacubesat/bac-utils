# SPDX-License-Identifier: MIT
"""The command line: standard flags, config and overrides, the outputs, exit codes."""

from __future__ import annotations

import csv
import json

from bac_magnetorquer_coil import __version__, cli

from bac_common.testing import assert_standard_flags, invoke

TOOL = "bac-magnetorquer-coil"
FEW = ["--set", "coil.max_turns=3"]


def call(*argv: str):
    return invoke(cli._main, list(argv))


def test_standard_flags():
    assert_standard_flags(cli._main, TOOL, __version__)


def test_no_command_prints_help():
    result = call()
    assert result.exit_code == 0
    assert "report" in result.stdout and "sweep" in result.stdout


def test_report_json_carries_config_and_result():
    result = call("report", "--json", *FEW, "--set", "coil.layers=2")
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["result"]["turns_per_layer"] == 3
    assert data["config"]["coil"]["layers"] == 2
    assert data["config"]["drive"]["voltage"] == 5.0
    assert data["clearances"]["turn_to_turn"] >= data["config"]["coil"]["track_spacing"]


def test_report_table_names_the_target_and_warns():
    result = call("report", *FEW, "--set", "coil.layers=3")
    assert result.exit_code == 0, result.output
    assert "Dipole Moment" in result.stdout and "Target" in result.stdout
    assert __version__ in result.stdout and "Warnings" in result.stdout  # opening and summary
    assert "MTQ_B pad" in result.stdout


def test_bad_settings_exit_2():
    assert call("report", "--set", "coil.trackwidth=1").exit_code == 2
    assert call("report", "--set", "coil.pack=middle").exit_code == 2
    assert call("report", "--set", "nonsense").exit_code == 2
    assert call("sweep", "--vary", "coil.layers").exit_code == 2
    assert call("sweep", "--vary", "coil.layers=2", "--metric", "nonsense").exit_code == 2


def test_no_turn_fits_exits_1():
    result = call("report", "--set", "coil.margin_outer=30")
    assert result.exit_code == 1
    assert "no turn fits" in result.output


def test_init_writes_the_example_once(tmp_path):
    target = tmp_path / "xy-2u.toml"
    first = call("--config", str(target), "--init")
    assert first.exit_code == 0 and target.exists()
    target.write_text(target.read_text().replace("layers = 4", "layers = 2"))
    second = call("--config", str(target), "--init")
    assert second.exit_code == 0 and "left unchanged" in second.stdout
    data = json.loads(call("--config", str(target), "report", "--json", *FEW).stdout)
    assert data["config"]["coil"]["layers"] == 2
    assert data["config"]["mtq_b"]["tab"] == "b"


def test_missing_config_is_an_error(tmp_path):
    assert call("--config", str(tmp_path / "none.toml"), "report").exit_code == 1


def test_render_kicad_and_sweep_write_files(tmp_path):
    png, pcb, table, plot = (tmp_path / n for n in ("coil.png", "coil.kicad_pcb", "sweep.csv", "sweep.png"))
    assert call("render", "-o", str(png), "--dpi", "60", *FEW).exit_code == 0
    assert png.read_bytes()[:4] == b"\x89PNG"
    assert call("kicad", "-o", str(pcb), *FEW).exit_code == 0
    assert "MTQ_A" in pcb.read_text() and "MTQ_B" in pcb.read_text()
    result = call("sweep", "--vary", "coil.layers=2,4", "-o", str(table), "--plot", str(plot), *FEW)
    assert result.exit_code == 0, result.output
    rows = list(csv.DictReader(table.open()))
    assert [r["coil.layers"] for r in rows] == ["2", "4"]
    assert plot.exists()


def test_dry_run_writes_nothing(tmp_path):
    for argv in (
        ("render", "-o", "coil.png", "--dry-run", *FEW),
        ("--dry-run", "kicad", "-o", "coil.kicad_pcb", *FEW),
        ("sweep", "--vary", "coil.layers=2,4", "-o", "sweep.csv", "--plot", "sweep.png", "--dry-run", *FEW),
        ("--config", "xy-2u.toml", "--dry-run", "--init"),
    ):
        result = call(*argv)
        assert result.exit_code == 0, result.output
        assert "Would write" in result.stdout
    assert not [p for p in tmp_path.iterdir() if p.is_file()]


def test_a_replaced_file_is_named_as_such():
    assert "Wrote" in call("kicad", *FEW).stdout
    assert "Replaced" in call("kicad", *FEW).stdout


def test_boards_lists_the_preset():
    for argv in ("boards", "-l"):
        assert call(argv).stdout.split() == ["magnetorquer-xy-2u-v1r2"]

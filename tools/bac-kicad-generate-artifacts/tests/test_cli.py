# SPDX-License-Identifier: MIT
"""The command line end to end, with kicad-cli replaced by the fake runner."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from bac_kicad_generate_artifacts import __version__, cli
from bac_kicad_generate_artifacts.stages import STAGE_NAMES
from PIL import Image

from bac_common.cad import read_step_header
from bac_common.testing import assert_standard_flags, invoke

TOOL = "bac-kicad-generate-artifacts"


def test_standard_flags(no_config):
    assert_standard_flags(cli._main, TOOL, __version__)


def test_help_fits_and_names_the_options(no_config):
    r = invoke(cli._main, ["--help"])
    assert r.exit_code == 0
    for word in (
        "--out-dir",
        "--only",
        "--skip",
        "--ibom",
        "--qr",
        "--patch",
        "--open",
        "--bom-scheme",
        "--freeze",
        "--config",
        "--init",
        "--dry-run",
    ):
        assert word in r.stdout
    assert "--debug" not in r.stdout and "--env-file" not in r.stdout and "--desktop" not in r.stdout
    assert max(len(line) for line in r.stdout.splitlines()) <= 80


def test_no_folder_is_a_usage_error(no_config):
    r = invoke(cli._main, [])
    assert r.exit_code == 2 and "at least one" in r.stderr


def test_unknown_stage_lists_the_stages(fake, synth):
    r = invoke(cli._main, ["--only", "render,gerber", str(synth)])
    assert r.exit_code == 2
    assert "Unknown stage: gerber" in r.stderr and ", ".join(STAGE_NAMES) in r.stderr


def test_missing_programs_are_named(no_config, monkeypatch, synth):
    # a machine with kicad-cli installed must see the same result: the lookup happens at call time
    monkeypatch.setattr("bac_kicad_generate_artifacts.runner.shutil.which", lambda name: None)
    r = invoke(cli._main, [str(synth)])
    assert r.exit_code == 1 and "kicad-cli" in r.stderr and "rsvg-convert" in r.stderr
    monkeypatch.setattr("bac_kicad_generate_artifacts.runner.shutil.which", lambda name: f"/usr/bin/{name}")
    r = invoke(cli._main, ["--dry-run", "--only", "centroid", str(synth)])
    assert r.exit_code == 0, r.output


def test_relative_output_root_is_made_absolute(fake, synth, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = invoke(cli._main, ["--desktop", "out", "--only", "centroid", str(synth)])
    assert r.exit_code == 0, r.output
    (cmd,) = [c for c in fake.commands if c[1:4] == ["pcb", "export", "pos"]]
    assert cmd[cmd.index("--output") + 1].startswith(str(tmp_path / "out"))
    assert f"Output     {tmp_path / 'out' / 'bac-synth-v2r3'}" in r.stdout


def test_init_writes_the_config_once(no_config, tmp_path):
    plugin = (
        tmp_path
        / "home/.local/share/kicad/10.0/3rdparty/plugins/org_openscopeproject_InteractiveHtmlBom/generate_interactive_bom.py"
    )
    plugin.parent.mkdir(parents=True)
    plugin.write_text("# plugin")
    r = invoke(cli._main, ["--init"])
    assert r.exit_code == 0, r.output
    path = tmp_path / "config" / f"{TOOL}.toml"
    assert path.is_file() and "Wrote" in r.stdout
    text = path.read_text()
    assert f'script = "{plugin}"' in text and 'prefix = "bac"' in text and 'scheme = "thin"' in text
    assert "[metadata]" in r.stdout and "[ibom]" not in r.stdout  # Rich must not eat the table names as markup
    r = invoke(cli._main, ["--init"])
    assert r.exit_code == 0 and "left as it is" in r.stdout
    assert path.read_text() == text


def test_dry_run_writes_nothing(fake, synth, tmp_path):
    out = tmp_path / "out"
    cfg = tmp_path / "ga.toml"
    cfg.write_text(f'[ibom]\nscript = "{tmp_path / "plugin.py"}"\n')
    argv = [
        "--dry-run",
        "--qr",
        "https://bac.page/synth",
        "--ibom",
        "--desktop",
        str(out),
        "--config",
        str(cfg),
        str(synth),
    ]
    r = invoke(cli._main, argv)
    assert r.exit_code == 0, r.output
    assert not out.exists()
    assert "dry run" in r.stdout and "Planned" in r.stdout
    assert "· QR code" in r.stdout and "encodes 'https://bac.page/synth'" in r.stdout
    assert "· Render → bac-synth-v2r3-render.webp" in r.stdout
    assert "· iBOM → bac-synth-v2r3-ibom.html" in r.stdout
    assert "· Zip → bac-synth-v2r3-<YYYY-MM-DD-HH-MM>.zip" in r.stdout
    # every kicad-cli call was recorded, none ran
    subs = fake.subcommands()
    assert "pcb export glb" in subs and "pcb export step" in subs and "sch export bom" in subs
    assert "pcb render --output" not in subs
    assert not (synth / ".work").exists()


def test_dry_run_validates(fake, synth, tmp_path):
    r = invoke(cli._main, ["--dry-run", "--ibom", "--desktop", str(tmp_path / "o"), str(synth)])
    assert r.exit_code == 1 and "✗ iBOM" in r.stdout and "plugin path" in r.stdout
    assert not (tmp_path / "o").exists()


def test_full_run_on_the_synthetic_project(fake, synth, tmp_path):
    out = tmp_path / "out"
    r = invoke(cli._main, ["--desktop", str(out), "--qr", "${COMMENT4}", str(synth)])
    assert r.exit_code == 0, r.output
    project_dir = out / "bac-synth-v2r3"
    names = sorted(p.name for p in project_dir.iterdir())
    (zip_name,) = [n for n in names if n.endswith(".zip")]
    assert sorted(set(names) - {zip_name}) == [
        "bac-synth-v2r3-bom.csv",
        "bac-synth-v2r3-model.step",
        "bac-synth-v2r3-pinout.webp",
        "bac-synth-v2r3-render.webp",
        "bac-synth-v2r3-schematic.pdf",
        "centroid",
        "drill",
        "gerber",
    ]
    assert re.fullmatch(r"bac-synth-v2r3-\d{4}-\d{2}-\d{2}-\d{2}-\d{2}\.zip", zip_name)
    assert f"✓ Zip → {zip_name}" in r.stdout
    # the QR stage worked on a copy, the project is untouched, the copy is gone
    assert "QR_MARKER" in (synth / "bac-synth-v2.kicad_pcb").read_text()
    assert not (project_dir / ".work").exists()
    assert "2 markers, encodes 'https://bac.page/synth'" in r.stdout
    # the exports came from the copy
    board_args = [c[-1] for c in fake.commands if c[1] == "pcb"]
    assert board_args and all(a.endswith(".work/project/bac-synth-v2.kicad_pcb") for a in board_args)
    sch_args = [c[-1] for c in fake.commands if c[1] == "sch"]
    assert sch_args and all(a == str(synth / "bac-synth-v2.kicad_sch") for a in sch_args)
    # images are 720 px squares and a 1920 × 1080 canvas
    with Image.open(project_dir / "bac-synth-v2r3-render.webp") as im:
        assert im.size == (720, 720) and im.mode == "RGBA"
    with Image.open(project_dir / "bac-synth-v2r3-pinout.webp") as im:
        assert im.size == (1920, 1080)
    # gerbers renamed to the scheme, display names and spaces gone, job file follows
    gerbers = sorted(p.name for p in (project_dir / "gerber").iterdir())
    assert "bac-synth-v2r3-In1_Cu.gbr" in gerbers and "bac-synth-v2r3-F_Silkscreen.gbr" in gerbers
    assert not any(" " in g for g in gerbers) and "bac-synth-v2r3-job.gbrjob" in gerbers
    job = json.loads((project_dir / "gerber" / "bac-synth-v2r3-job.gbrjob").read_text())
    assert all(f["Path"] in gerbers for f in job["FilesAttributes"])
    assert [p.name for p in (project_dir / "drill").iterdir()] == ["bac-synth-v2r3.drl"]
    with zipfile.ZipFile(project_dir / zip_name) as zf:
        members = zf.namelist()
    assert "gerber/bac-synth-v2r3-F_Cu.gbr" in members and "drill/bac-synth-v2r3.drl" in members
    assert "centroid/bac-synth-v2r3-centroid.pos" in members and len(members) == len(gerbers) + 2
    # the STEP header got its name
    assert read_step_header(project_dir / "bac-synth-v2r3-model.step").name == "bac-synth-v2r3-model.step"
    # four copper layers plus the fixed set, no User.Comments, zone fills as saved
    (gerber_cmd,) = [c for c in fake.commands if c[1:4] == ["pcb", "export", "gerbers"]]
    layers = gerber_cmd[gerber_cmd.index("--layers") + 1].split(",")
    assert layers[:4] == ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"] and "User.Comments" not in layers
    assert "--check-zones" not in gerber_cmd
    assert "✓ Render" in r.stdout and "✓ Zip" in r.stdout and "Done" in r.stdout
    assert "iBOM" not in r.stdout  # opt-in, not asked for


def test_config_drives_prefix_metadata_and_qr(fake, synth, tmp_path):
    cfg = tmp_path / "ga.toml"
    cfg.write_text(
        f'[output]\nroot = "{tmp_path / "root"}"\n[naming]\nprefix = "acme"\nhardware_root = "hw"\n'
        '[metadata]\nauthor = "Mänu"\norganization = "Build a CubeSat"\n[qr]\ntext = "https://bac.page/${REVISION}"\n'
    )
    r = invoke(cli._main, ["--config", str(cfg), str(synth)])
    assert r.exit_code == 0, r.output
    # the prefix is not "bac", so the stem's bac- stays part of the name
    project_dir = tmp_path / "root" / "acme-eps-bac-synth-v2r3"
    assert (project_dir / "acme-eps-bac-synth-v2r3-render.webp").is_file()
    header = read_step_header(project_dir / "acme-eps-bac-synth-v2r3-model.step")
    assert header.author == ["Mänu"] and header.organization == ["Build a CubeSat"]
    assert "encodes 'https://bac.page/3'" in r.stdout
    assert f"config {cfg}" in r.stdout
    assert "Mänu, Build a CubeSat" in r.stdout


def test_panel_skips_the_schematic_stages(fake, panel, tmp_path):
    out = tmp_path / "out"
    r = invoke(cli._main, ["--desktop", str(out), str(panel)])
    assert r.exit_code == 0, r.output
    assert "a panel" in r.stdout
    for label in ("Schematic", "Pinout", "BOM"):
        assert f"· {label} – skipped (panel)" in r.stdout
    assert "✓ Render" in r.stdout and "✓ Gerbers" in r.stdout
    (gerber_cmd,) = [c for c in fake.commands if c[1:4] == ["pcb", "export", "gerbers"]]
    assert gerber_cmd[gerber_cmd.index("--layers") + 1].endswith(",Edge.Cuts,User.Comments")
    assert not any(c[1] == "sch" for c in fake.commands)
    names = sorted(p.name for p in (out / "bac-synth-panel-v1r1").iterdir())
    assert "bac-synth-panel-v1r1-render.webp" in names and not any("bom" in n or "schematic" in n for n in names)


def test_ibom_stage(fake, synth, tmp_path):
    cfg = tmp_path / "ga.toml"
    plugin = tmp_path / "generate_interactive_bom.py"
    plugin.write_text("# plugin")
    cfg.write_text(f'[ibom]\nscript = "{plugin}"\npython = "/opt/kicad/python3"\n')
    r = invoke(cli._main, ["--config", str(cfg), "--desktop", str(tmp_path / "o"), "--only", "ibom", str(synth)])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "o" / "bac-synth-v2r3" / "bac-synth-v2r3-ibom.html").is_file()
    probe = [c for c in fake.commands if c[1:3] == ["-c", "import pcbnew"]]
    assert probe[0][0] == "/opt/kicad/python3"  # the configured interpreter is probed first
    (ibom_cmd,) = [c for c in fake.commands if str(plugin) in c]
    assert ibom_cmd[0] == "/opt/kicad/python3" and "--dark-mode" in ibom_cmd
    # the plugin resolves --dest-dir against the board's folder: both paths must be absolute
    assert Path(ibom_cmd[ibom_cmd.index("--dest-dir") + 1]).is_absolute()
    assert Path(ibom_cmd[ibom_cmd.index("--netlist-file") + 1]).is_absolute()
    assert any(c[1:4] == ["sch", "export", "netlist"] and "kicadxml" in c for c in fake.commands)


def test_ibom_without_plugin_or_pcbnew(fake, synth, tmp_path):
    r = invoke(cli._main, ["--desktop", str(tmp_path / "o"), "--ibom", "--only", "ibom", str(synth)])
    assert r.exit_code == 1 and "✗ iBOM" in r.stdout and "plugin path" in r.stdout
    cfg = tmp_path / "ga.toml"
    plugin = tmp_path / "generate_interactive_bom.py"
    plugin.write_text("# plugin")
    cfg.write_text(f'[ibom]\nscript = "{plugin}"\n')
    fake.pcbnew = False
    r = invoke(
        cli._main, ["--config", str(cfg), "--desktop", str(tmp_path / "o"), "--ibom", "--only", "ibom", str(synth)]
    )
    assert r.exit_code == 1 and "pcbnew" in r.stdout


def test_only_and_skip(fake, synth, tmp_path):
    r = invoke(cli._main, ["--desktop", str(tmp_path / "o"), "--skip", "step,zip,pinout", str(synth)])
    assert r.exit_code == 0, r.output
    assert "STEP" not in r.stdout and "Zip" not in r.stdout and "Pinout" not in r.stdout
    assert "✓ Render" in r.stdout and "✓ Gerbers" in r.stdout
    fake.commands.clear()
    r = invoke(cli._main, ["--desktop", str(tmp_path / "o2"), "--only", "centroid", str(synth)])
    assert r.exit_code == 0 and fake.subcommands() == ["sch export netlist", "pcb export pos"]
    r = invoke(cli._main, ["--desktop", str(tmp_path / "o3"), "--only", "render", "--skip", "render", str(synth)])
    assert r.exit_code == 0 and "No stages selected" in r.stdout


def test_a_failing_stage_marks_the_project_and_the_run_continues(fake, synth, tmp_path):
    fake.fail = {"pcb export step"}
    out = tmp_path / "o"
    r = invoke(cli._main, ["--desktop", str(out), str(synth)])
    assert r.exit_code == 1
    assert "✗ STEP → bac-synth-v2r3-model.step: kicad-cli failed (exit 1): Error: something kicad-cli says" in r.stdout
    assert "✓ Zip" in r.stdout  # later stages still ran
    assert "Failed" in r.stdout and not (out / "bac-synth-v2r3" / ".work").exists()


def test_several_projects_and_a_bad_folder(fake, synth, panel, tmp_path):
    r = invoke(
        cli._main,
        ["--desktop", str(tmp_path / "o"), "--only", "centroid", str(synth), str(tmp_path / "nowhere"), str(panel)],
    )
    assert r.exit_code == 1
    assert r.stdout.count("✓ Centroid") == 2
    assert "Not a directory" in r.stdout
    assert "Projects" in r.stdout and "Failed" in r.stdout


def test_patch_revision(fake, synth, tmp_path):
    r = invoke(cli._main, ["--desktop", str(tmp_path / "o"), "--patch", "1", "--only", "bom,centroid", str(synth)])
    assert r.exit_code == 0, r.output
    d = tmp_path / "o" / "bac-synth-v2r3.1"
    assert (d / "bac-synth-v2r3.1-bom.csv").is_file() and (d / "centroid" / "bac-synth-v2r3.1-centroid.pos").is_file()


def test_debug_keeps_the_work_folder_and_shows_commands(fake, synth, tmp_path):
    r = invoke(cli._main, ["--debug", "--desktop", str(tmp_path / "o"), "--only", "qr,render", "--qr", "x", str(synth)])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "o" / "bac-synth-v2r3" / ".work" / "project" / "bac-synth-v2.kicad_pcb").is_file()
    assert "$ /usr/bin/kicad-cli pcb export glb" in r.stdout


def test_qr_without_marker_fails_that_stage(fake, dsw, synth, tmp_path, monkeypatch):
    board = synth / "bac-synth-v2.kicad_pcb"
    board.write_text(board.read_text().replace("QR_MARKER", "OTHER"))
    r = invoke(cli._main, ["--desktop", str(tmp_path / "o"), "--qr", "x", "--only", "qr,render", str(synth)])
    assert r.exit_code == 1 and "No QR_MARKER text box" in r.stdout
    # the render still ran, from the original board
    assert any(c[1:4] == ["pcb", "export", "glb"] and c[-1] == str(board) for c in fake.commands)


def test_render_kicad_uses_kicad_clis_own_render(fake, synth, tmp_path):
    r = invoke(cli._main, ["--desktop", str(tmp_path / "o"), "--only", "render", "--render", "kicad", str(synth)])
    assert r.exit_code == 0, r.output
    subs = fake.subcommands()
    assert "pcb render --output" in subs and "pcb export glb" not in subs
    line = next(ln for ln in r.stdout.splitlines() if "Render →" in ln)
    assert "render kicad" in r.stdout and "gizmo" not in line and "triangles" not in line
    with Image.open(tmp_path / "o" / "bac-synth-v2r3" / "bac-synth-v2r3-render.webp") as im:
        assert im.size == (720, 720)


def test_render_engine_and_mask_come_from_the_config_and_the_flags_win(fake, synth, tmp_path):
    cfg = tmp_path / "cfg.toml"
    cfg.write_text('[render]\nengine = "kicad"\nmask_color = "blue"\n')
    common = ["--desktop", str(tmp_path / "o"), "--only", "render", "--config", str(cfg)]
    assert invoke(cli._main, [*common, str(synth)]).exit_code == 0
    assert "pcb render --output" in fake.subcommands()
    fake.commands.clear()
    r = invoke(cli._main, [*common, "--render", "bac", str(synth)])
    assert r.exit_code == 0 and "pcb export glb" in fake.subcommands()
    assert "mask blue" in r.stdout.replace("\n", " ")
    r = invoke(cli._main, [*common, "--render", "bac", "--mask-color", "#101010", str(synth)])
    assert r.exit_code == 0 and "mask #101010" in r.stdout.replace("\n", " ")


def test_a_bad_mask_color_is_refused(fake, synth, tmp_path):
    r = invoke(cli._main, ["--mask-color", "teal", str(synth)])
    assert r.exit_code == 2 and "--mask-color: mask color must be one of" in r.output
    cfg = tmp_path / "cfg.toml"
    cfg.write_text('[render]\nmask_color = "teal"\n')
    r = invoke(cli._main, ["--config", str(cfg), str(synth)])
    assert r.exit_code == 1 and "mask_color in [render]" in r.output
    cfg.write_text('[render]\nengine = "blender"\n')
    r = invoke(cli._main, ["--config", str(cfg), str(synth)])
    assert r.exit_code == 1 and "engine in [render] must be one of bac, kicad" in r.output


def test_deployment_switch_fixture(fake, dsw, tmp_path):
    out = tmp_path / "o"
    r = invoke(cli._main, ["--desktop", str(out), "--qr", "${COMMENT4}", str(dsw)])
    assert r.exit_code == 0, r.output
    d = out / "bac-deployment-switch-v1r1"
    assert (d / "bac-deployment-switch-v1r1-render.webp").is_file()
    assert "1 marker, encodes 'https://bac.page/dsw-v1'" in r.stdout
    gerbers = sorted(p.name for p in (d / "gerber").iterdir())
    assert "bac-deployment-switch-v1r1-F_Cu.gbr" in gerbers and not any("MIX" in g for g in gerbers)


def test_bom_with_catalogs(fake, synth, tmp_path):
    from genart_testkit import CATALOG

    cfg = tmp_path / "ga.toml"
    cfg.write_text(
        f'[catalog]\npassives = "{CATALOG / "passives"}"\nics = "{CATALOG / "ics"}"\nother = "{CATALOG / "other"}"\n'
    )
    r = invoke(cli._main, ["--config", str(cfg), "--desktop", str(tmp_path / "o"), "--only", "bom", str(synth)])
    assert r.exit_code == 0, r.output
    assert "catalog 15 passives, 15 ICs, 7 other" in r.stdout
    assert (
        "✓ BOM → bac-synth-v2r3-bom{,-dev,-flight,-jlcpcb,-issues}.csv (11/13 dev, 9/12 flight resolved, 1 not fitted"
        in r.stdout
    )
    d = tmp_path / "o" / "bac-synth-v2r3"
    names = sorted(p.name for p in d.iterdir())
    assert names == [
        "bac-synth-v2r3-bom-dev.csv",
        "bac-synth-v2r3-bom-flight.csv",
        "bac-synth-v2r3-bom-issues.csv",
        "bac-synth-v2r3-bom-jlcpcb.csv",
        "bac-synth-v2r3-bom.csv",
    ]
    plain = (d / "bac-synth-v2r3-bom.csv").read_text()  # the thin columns; the per-footprint column folded into Qty
    assert (
        plain
        == '"Reference","Qty","Value","Footprint","Manufacturer PN","DNP","Build","Datasheet"\n"J401, J601","8","Landing pad","x","x","","x","x"\n'
    )
    assert "TNPW06034K70FHEA" in (d / "bac-synth-v2r3-bom-flight.csv").read_text()
    exports = [c for c in fake.commands if c[1:4] == ["sch", "export", "bom"]]
    assert len(exports) == 2 and exports[1][exports[1].index("--fields") + 1].startswith("Reference,${QUANTITY}")
    assert exports[0][exports[0].index("--fields") + 1].endswith(",Build,Datasheet,Qty per footprint")

    fake.commands.clear()
    r = invoke(cli._main, ["--config", str(cfg), "--dry-run", "--only", "bom", str(synth)])
    assert r.exit_code == 0 and "· BOM → bac-synth-v2r3-bom.csv (with dev, flight, jlcpcb and issues)" in r.stdout


def test_bom_without_catalogs_is_the_plain_export(fake, synth, tmp_path):
    r = invoke(cli._main, ["--desktop", str(tmp_path / "o"), "--only", "bom", str(synth)])
    assert r.exit_code == 0, r.output
    assert " ICs" not in r.stdout
    assert sorted(p.name for p in (tmp_path / "o" / "bac-synth-v2r3").iterdir()) == ["bac-synth-v2r3-bom.csv"]
    assert len([c for c in fake.commands if c[1:4] == ["sch", "export", "bom"]]) == 1


def test_legacy_scheme_skips_the_catalogs(fake, synth, tmp_path):
    from genart_testkit import CATALOG

    cfg = tmp_path / "ga.toml"
    cfg.write_text(f'[catalog]\npassives = "{CATALOG / "passives"}"\nics = "{tmp_path / "nowhere"}"\n')
    args = ["--config", str(cfg), "--desktop", str(tmp_path / "o"), "--only", "bom", str(synth)]
    r = invoke(cli._main, ["--bom-scheme", "legacy", *args])
    assert r.exit_code == 0, r.output  # the missing IC catalog is never read
    assert "bom scheme legacy – the symbols' own fields, no catalog resolution" in r.stdout
    assert "✓ BOM → bac-synth-v2r3-bom.csv (" in r.stdout and " B, legacy scheme, " in r.stdout
    assert sorted(p.name for p in (tmp_path / "o" / "bac-synth-v2r3").iterdir()) == ["bac-synth-v2r3-bom.csv"]
    export = next(c for c in fake.commands if c[1:4] == ["sch", "export", "bom"])
    assert export[export.index("--fields") + 1].startswith("${ITEM_NUMBER},Reference,${QUANTITY},Manufacturer,")
    plain = (tmp_path / "o" / "bac-synth-v2r3" / "bac-synth-v2r3-bom.csv").read_text()
    assert plain.startswith('"#","Designator","Qty","Manufacturer"') and "Qty per footprint" not in plain
    # the same through the config, and --freeze refused on a legacy project
    cfg.write_text('[bom]\nscheme = "legacy"\n')
    args[args.index("bom")] = "freeze"
    r = invoke(cli._main, ["--freeze", "dev", *args])
    assert r.exit_code == 2 and "legacy-scheme project cannot be frozen" in r.stderr
    r = invoke(cli._main, args)
    assert r.exit_code == 2 and "--only freeze needs the build" in r.stderr


def test_thin_scheme_hints_at_legacy_fields(fake, synth, tmp_path):
    sheet = next(synth.glob("*.kicad_sch"))
    text = sheet.read_text().rstrip()
    assert text.endswith(")")
    sheet.write_text(text[:-1] + '\t(property "C Class" "X7R" (at 0 0 0))\n)\n')
    r = invoke(cli._main, ["--desktop", str(tmp_path / "o"), "--dry-run", "--only", "bom", str(synth)])
    assert r.exit_code == 0, r.output
    assert "carry the legacy rating fields (C Class, R Rated Power); --bom-scheme legacy fits them" in r.stdout
    r = invoke(
        cli._main,
        ["--bom-scheme", "legacy", "--desktop", str(tmp_path / "o"), "--dry-run", "--only", "bom", str(synth)],
    )
    assert "legacy rating fields" not in r.stdout


def test_old_parts_key_still_works_with_a_warning(fake, synth, tmp_path):
    from genart_testkit import CATALOG

    cfg = tmp_path / "ga.toml"
    cfg.write_text(f'[catalog]\nparts = "{CATALOG / "other"}"\n')
    r = invoke(
        cli._main, ["--config", str(cfg), "--desktop", str(tmp_path / "o"), "--dry-run", "--only", "bom", str(synth)]
    )
    assert r.exit_code == 0, r.output
    assert "! Config: parts in [catalog] is now other" in r.stdout and "catalog 0 passives, 0 ICs, 7 other" in r.stdout


def test_missing_catalog_file_stops_the_run(fake, synth, tmp_path):
    cfg = tmp_path / "ga.toml"
    cfg.write_text(f'[catalog]\nics = "{tmp_path}"\n')
    r = invoke(cli._main, ["--config", str(cfg), "--only", "bom", str(synth)])
    assert r.exit_code == 1 and "IC catalog file missing" in r.stderr and "Check ics in [catalog]" in r.stderr


def test_default_output_is_the_boards_release_folder(fake, synth, tmp_path):
    r = invoke(cli._main, ["--only", "render,centroid", str(synth)])
    assert r.exit_code == 0, r.output
    out = synth.parent / "releases" / "v2r3" / "artifacts"
    assert (out / "bac-synth-v2r3-render.webp").is_file()
    assert not (tmp_path / "Desktop").exists()
    assert "releases/<vXrY>/artifacts" in r.stdout


def test_out_dir_and_the_old_desktop_flag_name_the_root(fake, synth, tmp_path):
    for flag, name in (("--out-dir", "a"), ("--desktop", "b")):
        r = invoke(cli._main, [flag, str(tmp_path / name), "--only", "render", str(synth)])
        assert r.exit_code == 0, r.output
        assert (tmp_path / name / "bac-synth-v2r3" / "bac-synth-v2r3-render.webp").is_file()
    assert not (synth.parent / "releases").exists()


def test_config_root_desktop_keeps_the_old_default(fake, synth, tmp_path):
    cfg = tmp_path / "ga.toml"
    cfg.write_text('[output]\nroot = "desktop"\n')
    r = invoke(cli._main, ["--config", str(cfg), "--only", "render", str(synth)])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "Desktop" / "bac-synth-v2r3" / "bac-synth-v2r3-render.webp").is_file()


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
@pytest.mark.parametrize(("ignore", "warned"), [("", True), ("**/releases/*\n", False)])
def test_release_folder_not_ignored_by_git_is_flagged(fake, synth, tmp_path, monkeypatch, ignore, warned):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")  # no machine-wide excludes file
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    repo = tmp_path / "hw"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)  # noqa: S603, S607
    (repo / ".gitignore").write_text(ignore)
    r = invoke(cli._main, ["--only", "render", str(synth)])
    assert r.exit_code == 0, r.output
    assert ("not ignored by git" in r.output) is warned


def test_dry_run_with_the_default_output_writes_nothing(fake, synth):
    before = sorted(p.relative_to(synth.parent) for p in synth.parent.rglob("*"))
    r = invoke(cli._main, ["--dry-run", "--qr", "x", str(synth)])
    assert r.exit_code == 0, r.output
    assert sorted(p.relative_to(synth.parent) for p in synth.parent.rglob("*")) == before


def test_project_in_its_board_folder_keeps_its_releases_out_of_the_copies(fake, synth):
    flat = synth.parent  # the project files directly in the board folder
    for f in synth.iterdir():
        shutil.move(str(f), flat / f.name)
    synth.rmdir()
    r = invoke(cli._main, ["--qr", "x", "--only", "qr,render", str(flat)])
    assert r.exit_code == 0, r.output
    out = flat / "releases" / "v2r3" / "artifacts"
    assert (out / "bac-synth-v2r3-render.webp").is_file()
    r = invoke(cli._main, ["--qr", "x", "--only", "qr,render", str(flat)])  # again, with releases/ in place
    assert r.exit_code == 0, r.output

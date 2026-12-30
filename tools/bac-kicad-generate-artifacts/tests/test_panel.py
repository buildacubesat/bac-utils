# SPDX-License-Identifier: MIT
"""The KiKit panel, DNP between schematic and board, the one tag of a run and the release summary."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from bac_kicad_generate_artifacts import cli
from bac_kicad_generate_artifacts.panel import find_preset, read_preset
from bac_kicad_generate_artifacts.placement import Mismatch, compare, schematic_dnp, write_marked
from bac_kicad_generate_artifacts.summary import repo_url

from bac_common.errors import ConfigError, ExternalToolError
from bac_common.testing import invoke

BOARD = "bac-synth-v2.kicad_pcb"
PANEL = "bac-synth-v2r3-panelized-4x1"


def _netlist(**dnp: bool) -> str:
    comps = "".join(
        f'<comp ref="{ref}"><value>x</value><property name="Sheetname" value=""/>'
        + ('<property name="dnp"/>' if on else "")
        + "</comp>"
        for ref, on in dnp.items()
    )
    return f'<export version="E"><components>{comps}</components></export>'


def _preset(path: Path, rows: object = "4", cols: object = "1") -> Path:
    path.write_text(json.dumps({"layout": {"type": "grid", "rows": rows, "cols": cols}}))
    return path


@pytest.fixture
def kikit(monkeypatch):
    monkeypatch.setattr("bac_kicad_generate_artifacts.panel.shutil.which", lambda name: f"/usr/bin/{name}")


@pytest.fixture
def preset(synth) -> Path:
    return _preset(synth.parent / "synth-panel-4x1-kikit-v1.8-conf.json")


# --- the preset -------------------------------------------------------------


def test_the_nearest_preset_is_found_up_to_the_checkout(tmp_path):
    repo = tmp_path / "repo"
    board = repo / "bacbus" / "interconnect-55mm"
    (board / "kicad10").mkdir(parents=True)
    (repo / ".git").mkdir()
    _preset(tmp_path / "x-panel-9x9-kikit.json")  # outside the checkout: never taken
    with pytest.raises(ConfigError, match="No panel preset"):
        find_preset(board / "kicad10", board)
    shared = _preset(repo / "bacbus" / "interconnect-panel-5x5-kikit-v1.8-conf.json", 5, 5)
    (repo / "bacbus" / "other.json").write_text("{}")
    assert find_preset(board / "kicad10", board) == shared
    own = _preset(board / "interconnect-55mm-panel-4x4-kikit-v1.7-conf.json", 4, 4)
    assert find_preset(board / "kicad10", board) == own
    _preset(board / "interconnect-55mm-panel-5x5-kikit-v1.8-conf.json", 5, 5)
    with pytest.raises(ConfigError, match="4x4-kikit.*5x5-kikit"):
        find_preset(board / "kicad10", board)


def test_the_preset_gives_the_panel_size(tmp_path):
    assert read_preset(_preset(tmp_path / "a-panel-4x1-kikit-v1.8-conf.json")).size == "4x1"
    turned = read_preset(_preset(tmp_path / "b-panel-1x4-kikit.json"))  # columns first: the name decides
    assert turned.size == "1x4" and turned.boards == 4
    assert read_preset(_preset(tmp_path / "c-55mm-panel-kikit.json", 2, 3)).size == "2x3"
    with pytest.raises(ConfigError, match="4 rows of 1 boards, its name says 5x5"):
        read_preset(_preset(tmp_path / "d-panel-5x5-kikit.json"))
    commented = tmp_path / "e-panel-2x2-kikit.json"
    commented.write_text('{ // KiKit reads comments\n "layout": {}}')
    assert read_preset(commented).size == "2x2"
    other = tmp_path / "f-panel-kikit.json"
    other.write_text('{"layout": {"type": "plugin"}}')
    with pytest.raises(ConfigError, match="how many boards"):
        read_preset(other)


# --- the panel stage --------------------------------------------------------


def test_panel_project_and_its_fabrication_set(fake, kikit, synth, preset):
    r = invoke(cli._main, ["--panel", "auto", "--only", "panel,gerbers,drills,centroid,zip", str(synth)])
    assert r.exit_code == 0, r.output
    target = synth.parent / PANEL
    assert sorted(p.name for p in target.iterdir()) == [
        f"{PANEL}.kicad_dru",
        f"{PANEL}.kicad_pcb",
        f"{PANEL}.kicad_prl",
        f"{PANEL}.kicad_pro",
    ]  # no lock file
    (cmd,) = [c for c in fake.commands if c[0].endswith("kikit")]
    assert cmd[1:4] == ["panelize", "--preset", str(preset)] and cmd[-2] == str(synth / BOARD)
    assert cmd[cmd.index("--debug") + 1] == "deterministic: true"
    out = synth.parent / "releases" / "v2r3" / "artifacts"
    made = out / "panelized-4x1"
    assert (out / "gerber" / "bac-synth-v2r3-F_Cu.gbr").is_file()  # the board's own set is untouched
    assert (made / "gerber" / f"{PANEL}-F_Cu.gbr").is_file() and (
        made / "gerber" / f"{PANEL}-User_Comments.gbr"
    ).is_file()
    assert (made / "centroid" / f"{PANEL}-centroid.pos").is_file() and list(made.glob(f"{PANEL}-*.zip"))
    assert not (made / ".work").exists() and not (out / ".work").exists()
    assert "✓ Panel → " in r.stdout and "✓ Panel gerbers" in r.stdout and "4 boards" in r.stdout


def test_a_failed_panel_keeps_the_last_one(fake, kikit, synth, preset):
    target = synth.parent / PANEL
    target.mkdir()
    (target / f"{PANEL}.kicad_pcb").write_text("the last run's")
    fake.kikit_stderr = "An error occurred: No tabs could be placed\nNo output files produced\n"
    r = invoke(cli._main, ["--panel", str(preset), "--only", "panel", str(synth)])
    assert r.exit_code == 1 and "KiKit failed: No tabs could be placed" in " ".join(r.stdout.split())
    assert "Debug" not in r.stdout and "Panel gerbers" not in r.stdout
    assert (target / f"{PANEL}.kicad_pcb").read_text() == "the last run's"
    fake.kikit_stderr = ""
    (target / f"~{PANEL}.kicad_pcb.lck").write_text("")
    r = invoke(cli._main, ["--panel", "auto", "--only", "panel", str(synth)])
    assert r.exit_code == 1 and "open in KiCad" in " ".join(r.stdout.split())


def test_panel_is_made_from_the_board_with_the_qr_code(fake, kikit, synth, preset):
    r = invoke(cli._main, ["--panel", "auto", "--qr", "x", "--only", "qr,panel,drills", str(synth)])
    assert r.exit_code == 0, r.output
    assert "QR_MARKER" not in (synth.parent / PANEL / f"{PANEL}.kicad_pcb").read_text()
    board = synth / BOARD
    board.write_text(board.read_text().replace("QR_MARKER", "GONE"))
    r = invoke(cli._main, ["--panel", "auto", "--qr", "x", "--only", "qr,panel", str(synth)])
    assert r.exit_code == 1 and "Not panelizing" in r.stdout


def test_panel_files_take_the_boards_name_whatever_the_tag(fake, kikit, synth, preset):
    _title(synth / BOARD, '(rev "3")', '(rev "A")')
    r = invoke(cli._main, ["--only", "panel,centroid", str(synth)])
    assert r.exit_code == 0, r.output
    name = "bac-synth-v2r-A-panelized-4x1"
    made = synth.parent / "releases" / "v2r-A" / "artifacts" / "panelized-4x1"
    assert (synth.parent / name).is_dir() and (made / "centroid" / f"{name}-centroid.pos").is_file()


def test_a_frozen_project_is_not_panelized(fake, kikit, synth, preset, tmp_path):
    frozen = synth.parent / "bac-synth-v2-frozen-flight"
    shutil.copytree(synth, frozen)
    r = invoke(cli._main, ["--panel", "auto", "--only", "panel", "--out-dir", str(tmp_path / "o"), str(frozen)])
    assert r.exit_code == 1 and "A frozen project is not panelized" in r.stdout
    assert not (synth.parent / PANEL).exists()


def test_models_in_the_project_folder_are_found_from_the_panel(fake, kikit, synth, preset):
    board = synth / BOARD
    text = board.read_text()
    end = text.index("(attr smd)") + len("(attr smd)")
    board.write_text(text[:end] + '\n\t\t(model "${KIPRJMOD}/3d/a.step")' + text[end:])
    r = invoke(cli._main, ["--only", "panel,drills", str(synth)])
    assert r.exit_code == 0, r.output
    assert '(model "${KIPRJMOD}/../kicad10/3d/a.step")' in (synth.parent / PANEL / f"{PANEL}.kicad_pcb").read_text()


def test_panel_dry_run_writes_nothing(fake, kikit, synth, preset):
    before = sorted(synth.parent.rglob("*"))
    r = invoke(cli._main, ["--dry-run", "--panel", "auto", "--release-summary", str(synth)])
    assert r.exit_code == 0, r.output
    assert f"· Panel → {PANEL}/" in r.stdout and "· Panel artifacts → panelized-4x1/" in r.stdout
    assert sorted(synth.parent.rglob("*")) == before


def test_panel_usage(fake, synth, monkeypatch):
    r = invoke(cli._main, ["--panel", "nowhere.json", str(synth)])
    assert r.exit_code == 2 and "no such file" in r.stderr
    r = invoke(cli._main, ["--panel", "auto", "--only", "drills", str(synth)])
    assert r.exit_code == 0 and "the panel stage is not in this run" in r.stdout
    _preset(synth.parent / "s-panel-4x1-kikit.json")
    monkeypatch.setattr("bac_kicad_generate_artifacts.panel.shutil.which", lambda name: None)
    r = invoke(cli._main, ["--only", "panel", str(synth)])
    assert r.exit_code == 1 and "KiKit not found: kikit" in r.stdout


# --- DNP --------------------------------------------------------------------


def test_netlist_dnp(tmp_path):
    f = tmp_path / "n.xml"
    f.write_text(_netlist(R1=True, R2=False))
    assert schematic_dnp(f) == {"R1": True, "R2": False}
    f.write_text(_netlist(R1=False).replace("</comp>", '<property name="DNP" value="no"/></comp>'))
    assert schematic_dnp(f) == {"R1": False}  # a user field of that name is not the attribute
    f.write_text("not xml")
    with pytest.raises(ExternalToolError, match="no readable netlist"):
        schematic_dnp(f)


def test_marked_copy_carries_the_schematics_dnp(synth, tmp_path):
    board = synth / BOARD
    before = board.read_text()
    assert compare({"R1": True, "R2": False, "X9": True}, board) == Mismatch(schematic=("R1",))
    copy = write_marked(board, ("R1",), tmp_path / "marked")
    assert compare({"R1": True, "R2": False}, copy) == Mismatch()
    assert compare({"R1": False}, copy) == Mismatch(board=("R1",))
    assert board.read_text() == before and copy.with_suffix(".kicad_pro").is_file()
    assert len(copy.read_text()) == len(before) + len(" dnp")  # nothing else changed


def test_centroid_and_panel_leave_the_schematics_dnp_out(fake, kikit, synth, preset):
    fake.netlist = _netlist(R1=True, R2=False, U1=False)
    r = invoke(cli._main, ["--panel", "auto", "--only", "centroid,panel", str(synth)])
    assert r.exit_code == 0, r.output
    text = " ".join(r.stdout.split())
    assert "! DNP in the schematic but not on the board, left out here: R1. Run Update PCB from Schematic." in text
    pos = [c for c in fake.commands if c[1:4] == ["pcb", "export", "pos"]]
    assert pos[0][-1].endswith(f".work/marked/{BOARD}") and "--exclude-dnp" in pos[0]
    assert compare({"R1": True}, synth.parent / PANEL / f"{PANEL}.kicad_pcb") == Mismatch()
    assert fake.subcommands().count("sch export netlist") == 1 and text.count("DNP in the schematic") == 1


def test_dnp_on_the_board_only_is_named(fake, synth):
    board = synth / BOARD
    board.write_text(write_marked(board, ("R2",), synth.parent / "m").read_text())
    fake.netlist = _netlist(R1=False, R2=False)
    r = invoke(cli._main, ["--only", "centroid", str(synth)])
    assert r.exit_code == 0 and "so in the BOM only: R2" in " ".join(r.stdout.split())
    (cmd,) = [c for c in fake.commands if c[1:4] == ["pcb", "export", "pos"]]
    assert cmd[-1] == str(board)


# --- one tag per run --------------------------------------------------------


def _title(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))


def test_every_artifact_takes_the_boards_tag(fake, synth):
    _title(synth / BOARD, '(rev "3")', '(rev "2.1")')
    r = invoke(cli._main, ["--only", "schematic,bom,render", str(synth)])
    assert r.exit_code == 0, r.output
    out = synth.parent / "releases" / "v2r2.1" / "artifacts"
    assert sorted(p.name for p in out.iterdir()) == [
        "bac-synth-v2r2.1-bom.csv",
        "bac-synth-v2r2.1-render.webp",
        "bac-synth-v2r2.1-schematic.pdf",
    ]
    text = " ".join(r.stdout.split())
    assert "bac-synth-v2.kicad_sch says v2r3, bac-synth-v2.kicad_pcb v2r2.1 – every artifact takes v2r2.1" in text


def test_tag_option(fake, synth):
    r = invoke(cli._main, ["--tag", "v2r4.1", "--only", "drills", str(synth)])
    assert r.exit_code == 0 and "3 → v2r4.1 (--tag)" in r.stdout
    assert (synth.parent / "releases" / "v2r4.1" / "artifacts" / "drill").is_dir()
    assert invoke(cli._main, ["--tag", "2.1", str(synth)]).exit_code == 2
    r = invoke(cli._main, ["--tag", "v1r1", "--patch", "0", str(synth)])
    assert r.exit_code == 2 and "exclude each other" in r.stderr


def test_a_title_block_without_a_tag_is_warned_about(fake, synth):
    _title(synth / BOARD, '(rev "3")', '(rev "draft")')
    r = invoke(cli._main, ["--only", "drills", str(synth)])
    assert r.exit_code == 0 and "gives no vXrY tag (v2r-draft)" in " ".join(r.stdout.split())


# --- the release summary ----------------------------------------------------


def test_repo_url_never_carries_credentials():
    want = "https://codeberg.org/buildacubesat-project/bac-hardware"
    for remote in (
        "git@codeberg.org:buildacubesat-project/bac-hardware.git",
        "ssh://git@codeberg.org/buildacubesat-project/bac-hardware.git",
        "ssh://git@codeberg.org:22/buildacubesat-project/bac-hardware",
        "https://user:token@codeberg.org/buildacubesat-project/bac-hardware.git",
        want,
    ):
        assert repo_url(remote) == want
    assert repo_url("") == repo_url("/srv/git/x") == ""


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_release_summary_is_drafted_once(fake, kikit, synth, preset, tmp_path):
    repo = tmp_path / "hw"

    def git(*args: str) -> str:
        who = ["-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false"]
        done = subprocess.run(["git", "-C", str(repo), *who, *args], check=True, capture_output=True, text=True)
        return done.stdout.strip()

    git("init", "-q")
    git("remote", "add", "origin", "git@codeberg.org:buildacubesat-project/bac-hardware.git")
    cfg = tmp_path / "ga.toml"
    cfg.write_text('[naming]\nhardware_root = "hw"\n')
    argv = ["--config", str(cfg), "--panel", "auto", "--release-summary", "--skip", "render,step", str(synth)]
    r = invoke(cli._main, argv)
    assert r.exit_code == 0, r.output
    path = synth.parent / "releases" / "v2r3.md"
    text = path.read_text()
    url = "https://codeberg.org/buildacubesat-project/bac-hardware"
    assert text.startswith(f"![3D Render]({url}/releases/download/eps-synth-v2r3/bac-eps-synth-v2r3-render.webp)\n")
    for line in (
        "**Subsystem**: EPS",
        "* Gerbers, Drill and Centroid: Included (ZIP)",
        "* BOM: Included (CSV)",
        "* Panel File: Included in release (4x1)",
        "* 3D Render: Not Included",
        f"* [Commit `[hash]`]({url}/commit/[hash])",  # no tag yet
        f"* [Design files at this tag]({url}/src/tag/eps-synth-v2r3/eps/bac-synth-v2)",
        "### v2r4 To-Do",
    ):
        assert line in text.splitlines()
    path.write_text("the author's text")
    r = invoke(cli._main, argv)
    assert r.exit_code == 0 and "exists, left as it is" in " ".join(r.stdout.split())
    assert path.read_text() == "the author's text"
    path.unlink()
    git("add", "-A")
    git("commit", "-qm", "x")
    git("tag", "eps-synth-v2r3")
    invoke(cli._main, ["--config", str(cfg), "--only", "summary", str(synth)])
    head = git("rev-parse", "HEAD")
    assert f"* [Commit `{head[:10]}`]({url}/commit/{head})" in path.read_text()


def test_no_release_summary_from_a_failed_run(fake, synth):
    fake.fail = {"sch export bom"}
    r = invoke(cli._main, ["--release-summary", "--only", "bom,summary", str(synth)])
    assert r.exit_code == 1 and "Not drafting: bom failed" in r.stdout
    assert not (synth.parent / "releases" / "v2r3.md").exists()

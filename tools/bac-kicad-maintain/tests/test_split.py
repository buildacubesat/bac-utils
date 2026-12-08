# SPDX-License-Identifier: MIT
"""split-library: the packed library becomes a .kicad_symdir, the tables follow, the audit decides."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from bac_kicad_maintain import cli
from bac_kicad_maintain.audit import AuditError
from test_audit import SYMBOLS, make_repo

from bac_common.errors import BacError
from bac_common.testing import invoke

TESTS = Path(__file__).parent
FAKE = """#!{python}
import sys
sys.path.insert(0, {tests!r})
from pathlib import Path
from maintain_testkit import split_library
args = sys.argv[1:]
assert args[:3] == ["sym", "upgrade", "--force"] and args[3] == "--output", args
target, packed = Path(args[4]), Path(args[5])
assert args[4].endswith(("/", "\\\\")) and target.is_dir() and not any(target.iterdir())
written = split_library(packed, target)
{extra}
"""


def fake_cli(tmp_path: Path, extra: str = "") -> Path:
    path = tmp_path / "kicad-cli"
    path.write_text(FAKE.format(python=sys.executable, tests=str(TESTS), extra=extra), encoding="utf-8")
    path.chmod(0o755)
    return path


def setup(tmp_path: Path) -> tuple[Path, Path]:
    repo = make_repo(tmp_path / "hw")
    lib = "${BAC_LIB_DIR}/symbols/lib.kicad_sym"
    (repo / "templates/blank").mkdir(parents=True)
    (repo / "templates/blank/sym-lib-table").write_text(
        f'(sym_lib_table\n\t(version 7)\n\t(lib (name "bac") (type "KiCad") (uri "{lib}") (options "") (descr ""))\n'
        '\t(lib (name "elsewhere") (type "KiCad") (uri "${OTHER}/symbols/lib.kicad_sym") (options "") (descr ""))\n)\n',
        encoding="utf-8",
    )
    (repo / "README.md").write_text("The symbols are in lib.kicad_sym.\n", encoding="utf-8")
    home = tmp_path / "config"
    home.mkdir()
    (home / "sym-lib-table").write_text(
        f'(sym_lib_table\n\t(version 7)\n\t(lib (name "lib") (type "KiCad") (uri "{lib}") (options "") (descr ""))\n'
        '\t(lib (name "Device") (type "KiCad") (uri "/usr/share/kicad/symbols/Device.kicad_sym") (options "") '
        '(descr ""))\n)\n',
        encoding="utf-8",
    )
    return repo, home / "sym-lib-table"


def run(tmp_path: Path, repo: Path, *args: str):
    config = tmp_path / "maintain.toml"
    config.write_text('[audit]\nlibrary = "resources/kicad-libraries"\ncatalogs = ["resources/catalog/other"]\n')
    return invoke(cli._main, ["--config", str(config), "split-library", str(repo), *args])


def test_the_library_splits_and_every_table_follows(tmp_path):
    repo, global_table = setup(tmp_path)
    packed = repo / SYMBOLS
    symdir = packed.with_suffix(".kicad_symdir")
    r = run(tmp_path, repo, "--kicad-cli", str(fake_cli(tmp_path)), "--global-table", str(global_table), "--yes")
    assert r.exit_code == 0, r.stdout + r.stderr
    assert "The audit is unchanged" in r.stdout and "README.md" in r.stdout
    assert "${OTHER}/symbols/lib.kicad_sym uses another variable" in r.stdout + r.stderr
    assert sorted(p.name for p in symdir.iterdir())[:2] == ["#unused Dead B.kicad_sym", "#unused Twin.kicad_sym"]
    assert not packed.exists() and packed.with_name("lib.kicad_sym.bak").is_file()
    for table in (repo / "boards/x/sym-lib-table", repo / "templates/blank/sym-lib-table", global_table):
        text = table.read_text()
        assert "${BAC_LIB_DIR}/symbols/lib.kicad_symdir" in text and table.with_name("sym-lib-table.bak").is_file()
    assert '(name "lib") (type "KiCad") (uri "${BAC_LIB_DIR}/symbols/lib.kicad_symdir")' in global_table.read_text()
    assert "${OTHER}/symbols/lib.kicad_sym" in (repo / "templates/blank/sym-lib-table").read_text()
    assert "/usr/share/kicad/symbols/Device.kicad_sym" in global_table.read_text()
    r = run(tmp_path, repo, "--no-global-table")
    assert r.exit_code == 0 and "is split already" in r.stdout


def test_dry_run_and_json_write_nothing(tmp_path):
    repo, global_table = setup(tmp_path)
    before = {p: p.read_bytes() for p in repo.rglob("*") if p.is_file()}
    fake = str(fake_cli(tmp_path))
    r = run(tmp_path, repo, "--kicad-cli", fake, "--global-table", str(global_table), "--dry-run")
    assert r.exit_code == 0, r.stdout + r.stderr
    assert "boards/x/sym-lib-table" in r.stdout and "sym upgrade --force --output" in r.stdout
    r = run(tmp_path, repo, "--kicad-cli", "/nowhere/kicad-cli", "--no-global-table", "--dry-run")
    assert r.exit_code == 0 and "kicad-cli not found" in r.stdout
    assert "Tables to rewrite" in r.stdout
    r = run(tmp_path, repo, "--no-global-table", "--dry-run", "--json")
    out = json.loads(r.stdout)
    assert out["dry_run"] and out["symbols"] == 8 and len(out["tables"]) == 2 and not out["removed"]
    assert out["not_rewritten"][0]["nickname"] == "elsewhere" and out["mentions"] == [str(repo / "README.md")]
    assert {p: p.read_bytes() for p in repo.rglob("*") if p.is_file()} == before


def test_a_symbol_that_does_not_arrive_stops_the_split(tmp_path):
    repo, _ = setup(tmp_path)
    fake = fake_cli(tmp_path, "written[0].unlink()")
    table = (repo / "boards/x/sym-lib-table").read_text()
    r = run(tmp_path, repo, "--kicad-cli", str(fake), "--no-global-table", "--yes")
    assert r.exit_code == 1
    assert "'Live A' is missing from the folder" in r.stdout + r.stderr
    assert (repo / SYMBOLS).is_file() and (repo / "boards/x/sym-lib-table").read_text() == table
    r = run(tmp_path, repo, "--kicad-cli", str(fake), "--no-global-table", "--yes")
    assert r.exit_code == 2 and "exists next to lib.kicad_sym" in r.stdout + r.stderr


def test_a_failing_kicad_cli_stops_the_split(tmp_path):
    repo, _ = setup(tmp_path)
    r = run(tmp_path, repo, "--kicad-cli", str(fake_cli(tmp_path, "sys.exit(3)")), "--no-global-table", "--yes")
    assert r.exit_code == 1 and "exited with 3" in r.stdout + r.stderr
    assert (repo / SYMBOLS).is_file()


def test_an_audit_that_changes_restores_the_tables(tmp_path, monkeypatch):
    repo, global_table = setup(tmp_path)
    original = {t: t.read_text() for t in (repo / "boards/x/sym-lib-table", global_table)}
    monkeypatch.setattr(cli, "compare_reports", lambda before, after: ["new: symbols: symbol not placed X"])
    r = run(tmp_path, repo, "--kicad-cli", str(fake_cli(tmp_path)), "--global-table", str(global_table), "--yes")
    assert r.exit_code == 1 and "symbol not placed X" in r.stdout + r.stderr
    assert {t: t.read_text() for t in original} == original
    assert (repo / SYMBOLS).is_file() and (repo / SYMBOLS).with_suffix(".kicad_symdir").is_dir()


def test_the_reports_compare_by_finding_and_count(tmp_path):
    from bac_kicad_maintain.audit import Finding, Report
    from bac_kicad_maintain.split import compare_reports

    a = Report(symbols=[Finding("symbol not placed", "A", "x")], counts={"symbols": 2})
    b = Report(symbols=[Finding("symbol not placed", "B", "x")], counts={"symbols": 3})
    assert compare_reports(a, a) == []
    assert compare_reports(a, b) == [
        "new: symbols: symbol not placed B – x",
        "gone: symbols: symbol not placed A – x",
        "symbols: 2 before, 3 after",
    ]


def test_an_audit_that_fails_restores_the_tables(tmp_path, monkeypatch):
    repo, global_table = setup(tmp_path)
    original = {t: t.read_text() for t in (repo / "boards/x/sym-lib-table", global_table)}
    real = cli.load_repository

    def failing(*args, symbol_library=None, **kw):
        if symbol_library is not None:
            raise AuditError("a board KiCad saved meanwhile")
        return real(*args, **kw)

    monkeypatch.setattr(cli, "load_repository", failing)
    r = run(tmp_path, repo, "--kicad-cli", str(fake_cli(tmp_path)), "--global-table", str(global_table), "--yes")
    assert r.exit_code == 1 and "a board KiCad saved meanwhile" in r.stdout + r.stderr
    assert {t: t.read_text() for t in original} == original and (repo / SYMBOLS).is_file()
    r = run(tmp_path, repo, "--no-global-table", "--dry-run")
    assert r.exit_code == 2 and "the tables still name the file" in r.stdout + r.stderr

    def interrupted(*args, symbol_library=None, **kw):
        if symbol_library is not None:
            raise KeyboardInterrupt
        return real(*args, **kw)

    shutil.rmtree((repo / SYMBOLS).with_suffix(".kicad_symdir"))
    monkeypatch.setattr(cli, "load_repository", interrupted)
    run(tmp_path, repo, "--kicad-cli", str(fake_cli(tmp_path)), "--global-table", str(global_table), "--yes")
    assert {t: t.read_text() for t in original} == original


def test_a_table_that_cannot_be_written_restores_them_all_and_json_reports_it(tmp_path, monkeypatch):
    repo, global_table = setup(tmp_path)
    tables = [repo / "boards/x/sym-lib-table", repo / "templates/blank/sym-lib-table", global_table]
    original = {t: t.read_text() for t in tables}
    real = cli.write_back
    calls = []

    def flaky(path, text, *, backup):
        calls.append(path)
        if len(calls) == 2:
            path.write_text("")  # truncated, as a full disk leaves it
            raise BacError("No space left on device")
        return real(path, text, backup=backup)

    monkeypatch.setattr(cli, "write_back", flaky)
    fake = str(fake_cli(tmp_path))
    r = run(tmp_path, repo, "--kicad-cli", fake, "--global-table", str(global_table), "--yes", "--json")
    assert r.exit_code == 1
    out = json.loads(r.stdout)
    assert not out["removed"] and "No space left on device" in out["problems"][0]
    assert {t: t.read_text() for t in tables} == original and (repo / SYMBOLS).is_file()


def test_a_packed_file_that_cannot_go_says_the_split_is_done(tmp_path, monkeypatch):
    repo, _ = setup(tmp_path)

    def refuse(*_args):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(cli.os, "replace", refuse)
    r = run(tmp_path, repo, "--kicad-cli", str(fake_cli(tmp_path)), "--no-global-table", "--yes")
    assert r.exit_code == 1 and "The split is done" in r.stdout + r.stderr
    monkeypatch.undo()
    r = run(tmp_path, repo, "--no-global-table", "--dry-run")
    assert r.exit_code == 2 and "no table names the file any more" in r.stdout + r.stderr


def test_no_backup_removes_the_file_and_crlf_tables_keep_their_endings(tmp_path):
    repo, _ = setup(tmp_path)
    table = repo / "boards/x/sym-lib-table"
    table.write_bytes(table.read_bytes().replace(b"\n", b"\r\n"))
    r = run(tmp_path, repo, "--kicad-cli", str(fake_cli(tmp_path)), "--no-global-table", "--yes", "--no-backup")
    assert r.exit_code == 0, r.stdout + r.stderr
    data = table.read_bytes()
    assert b"lib.kicad_symdir" in data and data.count(b"\r\n") == data.count(b"\n")
    assert not (repo / SYMBOLS).exists() and not (repo / SYMBOLS).with_name("lib.kicad_sym.bak").exists()
    assert not table.with_name("sym-lib-table.bak").exists()


def test_a_bad_kicad_cli_or_global_table_is_refused_before_anything(tmp_path):
    repo, _ = setup(tmp_path)
    symdir = (repo / SYMBOLS).with_suffix(".kicad_symdir")
    r = run(tmp_path, repo, "--kicad-cli", str(tmp_path / "nope"), "--no-global-table", "--yes")
    assert r.exit_code == 2 and "No executable kicad-cli" in r.stdout + r.stderr and not symdir.exists()
    plain = tmp_path / "plain"
    plain.write_text("not a program")
    r = run(tmp_path, repo, "--kicad-cli", str(plain), "--no-global-table", "--yes")
    assert r.exit_code == 2 and not symdir.exists()
    r = run(tmp_path, repo, "--global-table", str(tmp_path / "missing"), "--dry-run")
    assert r.exit_code == 2 and "No sym-lib-table at" in r.stdout + r.stderr
    failing = tmp_path / "failing-cli"
    failing.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(3)\n", encoding="utf-8")
    failing.chmod(0o755)
    r = run(tmp_path, repo, "--kicad-cli", str(failing), "--no-global-table", "--yes")
    assert r.exit_code == 1 and not symdir.exists()  # the empty folder does not block the next run


def test_a_backslash_uri_is_reported(tmp_path):
    repo, _ = setup(tmp_path)
    blank = repo / "templates/blank/sym-lib-table"
    blank.write_text(
        blank.read_text().replace("${OTHER}/symbols/lib.kicad_sym", "${OTHER}\\\\symbols\\\\lib.kicad_sym")
    )
    r = run(tmp_path, repo, "--no-global-table", "--dry-run", "--json")
    assert json.loads(r.stdout)["not_rewritten"][0]["nickname"] == "elsewhere"


def test_a_relative_root_finds_the_tables(tmp_path, monkeypatch):
    repo, _ = setup(tmp_path)
    monkeypatch.chdir(repo)
    r = run(tmp_path, Path("."), "--kicad-cli", str(fake_cli(tmp_path)), "--no-global-table", "--yes")
    assert r.exit_code == 0, r.stdout + r.stderr
    assert "lib.kicad_symdir" in (repo / "boards/x/sym-lib-table").read_text()


def test_no_table_to_rewrite_stops_before_converting(tmp_path):
    repo, _ = setup(tmp_path)
    for table in (repo / "boards/x/sym-lib-table", repo / "templates/blank/sym-lib-table"):
        table.write_text(table.read_text().replace("${BAC_LIB_DIR}/symbols/lib.kicad_sym", "/elsewhere/lib.kicad_sym"))
    r = run(tmp_path, repo, "--no-global-table", "--dry-run")
    assert r.exit_code == 0 and "the run would stop here" in r.stdout
    r = run(tmp_path, repo, "--kicad-cli", str(fake_cli(tmp_path)), "--no-global-table", "--yes")
    assert r.exit_code == 2 and "No sym-lib-table" in r.stdout + r.stderr
    assert not (repo / SYMBOLS).with_suffix(".kicad_symdir").exists()

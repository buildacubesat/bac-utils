# SPDX-License-Identifier: MIT
"""The board's own checkout: catalogs and KiCad library from the tagged state, not from the main checkout."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest
from bac_kicad_generate_artifacts import cli
from bac_kicad_generate_artifacts.checkout import catalog_dirs, checkout_root, library_env
from bac_kicad_generate_artifacts.runner import Runner
from genart_testkit import CATALOG

from bac_common.errors import ConfigError
from bac_common.testing import invoke


def checkout(tmp_path: Path, name: str, *, worktree: bool = False) -> Path:
    """A repository folder like bac-hardware: .git (a file in a worktree), the catalogs and the library folder."""
    root = tmp_path / name
    (root / "resources" / "kicad-libraries").mkdir(parents=True)
    shutil.copytree(CATALOG, root / "resources" / "catalog")
    if worktree:
        (root / ".git").write_text("gitdir: /somewhere/.git/worktrees/x\n")
    else:
        (root / ".git").mkdir()
    return root


def test_the_checkout_is_found_from_the_board_folder(tmp_path):
    root = checkout(tmp_path, "wt", worktree=True)
    board = root / "eps" / "x" / "kicad10"
    board.mkdir(parents=True)
    assert checkout_root(board) == root.resolve()
    assert checkout_root(tmp_path) is None
    assert library_env(board) == {"BAC_LIB_DIR": str(root.resolve() / "resources" / "kicad-libraries")}
    assert library_env(tmp_path) == {}


def test_relative_catalogs_resolve_against_the_checkout_and_absolute_ones_outside_it_are_named(tmp_path):
    main, wt = checkout(tmp_path, "main"), checkout(tmp_path, "wt", worktree=True)
    board = wt / "eps" / "x" / "kicad10"
    board.mkdir(parents=True)
    rel = (Path("resources/catalog/passives"), None, Path("resources/catalog/other"))
    dirs, notes = catalog_dirs(rel, board)
    assert dirs == (wt.resolve() / rel[0], None, wt.resolve() / rel[2]) and notes == []
    dirs, notes = catalog_dirs((main / "resources/catalog/ics", None, None), board)
    assert dirs[0] == main / "resources/catalog/ics"
    assert notes == [f"Catalog {main / 'resources/catalog/ics'} is outside the board's checkout {wt.resolve()}"]
    assert catalog_dirs((main / "resources/catalog/ics", None, None), main / "eps")[1] == []
    with pytest.raises(ConfigError, match="is in no git checkout"):
        catalog_dirs(rel, tmp_path)


def test_the_runner_adds_the_library_to_the_environment(tmp_path):
    runner = Runner(env={"BAC_LIB_DIR": "/from/the/worktree"})
    probe = [sys.executable, "-c", "import os; print(os.environ['BAC_LIB_DIR'], 'PATH' in os.environ)"]
    assert runner(probe).stdout.split() == ["/from/the/worktree", "True"]
    plain = [sys.executable, "-c", "import os; print(os.environ.get('BAC_LIB_DIR', '-'))"]
    assert Runner()(plain).stdout.strip() == os.environ.get("BAC_LIB_DIR", "-")  # no env: the shell's own


def test_a_worktree_board_takes_its_own_catalogs_and_library(fake, tmp_path):
    from genart_testkit import SYNTH

    wt = checkout(tmp_path, "wt", worktree=True)
    board = wt / "eps" / "bac-synth-v2" / "kicad10"
    shutil.copytree(SYNTH, board)
    cfg = tmp_path / "ga.toml"
    cfg.write_text(
        '[catalog]\npassives = "resources/catalog/passives"\nics = "resources/catalog/ics"\n'
        'other = "resources/catalog/other"\n'
    )
    r = invoke(cli._main, ["--config", str(cfg), "--desktop", str(tmp_path / "o"), "--only", "bom", str(board)])
    assert r.exit_code == 0, r.output
    assert "catalog from each board's checkout" in r.stdout and "15 passives, 15 ICs, 7 other" in r.stdout
    assert "11/13 dev, 9/12 flight resolved" in r.stdout
    assert fake.env == {"BAC_LIB_DIR": str(wt.resolve() / "resources" / "kicad-libraries")}
    assert "Library" in r.stdout


def test_an_absolute_catalog_outside_the_checkout_is_named(fake, tmp_path):
    from genart_testkit import SYNTH

    wt = checkout(tmp_path, "wt", worktree=True)
    board = wt / "eps" / "bac-synth-v2" / "kicad10"
    shutil.copytree(SYNTH, board)
    cfg = tmp_path / "ga.toml"
    cfg.write_text(f'[catalog]\nics = "{CATALOG / "ics"}"\n')
    r = invoke(cli._main, ["--config", str(cfg), "--desktop", str(tmp_path / "o"), "--only", "bom", str(board)])
    assert r.exit_code == 0, r.output
    assert "is outside the board's checkout" in " ".join(r.stdout.split())


def test_a_relative_catalog_outside_any_checkout_fails_the_board(fake, synth, tmp_path):
    cfg = tmp_path / "ga.toml"
    cfg.write_text('[catalog]\nics = "resources/catalog/ics"\n')
    r = invoke(cli._main, ["--config", str(cfg), "--desktop", str(tmp_path / "o"), "--only", "bom", str(synth)])
    assert r.exit_code == 1 and "is in no git checkout" in " ".join((r.stdout + r.stderr).split())


def _synth_in(root: Path, sub: str = "eps") -> Path:
    from genart_testkit import SYNTH

    board = root / sub / "bac-synth-v2" / "kicad10"
    shutil.copytree(SYNTH, board)
    return board


RELATIVE = '[catalog]\npassives = "resources/catalog/passives"\nics = "resources/catalog/ics"\nother = "resources/catalog/other"\n'


def test_two_boards_from_two_checkouts_take_each_their_own(fake, tmp_path, monkeypatch):
    one, two = checkout(tmp_path, "one"), checkout(tmp_path, "Two-Worktree", worktree=True)
    (two / "resources/catalog/ics/bac-ics.csv").write_text(
        (two / "resources/catalog/ics/bac-ics.csv").read_text().splitlines()[0] + "\n"
    )  # the worktree's IC catalog: the header only
    seen = []
    real = type(fake).__call__

    def spy(self, cmd, **kw):
        seen.append(dict(self.env))
        return real(self, cmd, **kw)

    monkeypatch.setattr(type(fake), "__call__", spy)
    cfg = tmp_path / "ga.toml"
    cfg.write_text(RELATIVE)
    boards = [str(_synth_in(one)), str(_synth_in(two))]
    r = invoke(cli._main, ["--config", str(cfg), "--desktop", str(tmp_path / "o"), "--only", "bom", *boards])
    assert r.exit_code == 0, r.output
    out = " ".join(r.stdout.split())
    assert "15 passives, 15 ICs, 7 other" in out and "15 passives, 0 ICs, 7 other" in out
    libs = {e["BAC_LIB_DIR"] for e in seen}
    assert libs == {str(one.resolve() / "resources/kicad-libraries"), str(two.resolve() / "resources/kicad-libraries")}


def test_a_freeze_refuses_catalogs_from_outside_the_checkout(fake, tmp_path):
    wt = checkout(tmp_path, "Wt", worktree=True)
    board = _synth_in(wt)
    cfg = tmp_path / "ga.toml"
    cfg.write_text(f'[catalog]\nics = "{CATALOG / "ics"}"\n')
    r = invoke(
        cli._main,
        ["--config", str(cfg), "--desktop", str(tmp_path / "o"), "--freeze", "dev", "--only", "freeze", str(board)],
    )
    out = " ".join((r.stdout + r.stderr).split())
    assert r.exit_code == 1 and f"Catalog {CATALOG / 'ics'} is outside the board's checkout" in out
    assert "Set the [catalog] folders relative" in out


def test_stages_without_a_bom_do_not_read_the_catalogs(fake, synth, tmp_path):
    cfg = tmp_path / "ga.toml"
    cfg.write_text(RELATIVE)
    r = invoke(cli._main, ["--config", str(cfg), "--desktop", str(tmp_path / "o"), "--only", "schematic", str(synth)])
    assert r.exit_code == 0, r.output


def test_a_worktree_folder_still_gives_the_subsystem(tmp_path):
    from bac_kicad_generate_artifacts.project import detect_subsystem

    wt = checkout(tmp_path, "bac-hardware-swd-v1r1", worktree=True)
    board = wt / "utilities" / "swd-breakout" / "kicad10"
    board.mkdir(parents=True)
    assert detect_subsystem(board, "bac-hardware") == "utilities"
    plain = tmp_path / "elsewhere" / "proj" / "kicad10"
    plain.mkdir(parents=True)
    (tmp_path / "elsewhere" / ".git").mkdir()
    assert detect_subsystem(plain, "bac-hardware") is None  # a checkout without the KiCad library

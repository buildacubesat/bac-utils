# SPDX-License-Identifier: MIT
"""The symbol-library reader: packed files and .kicad_symdir folders alike."""

from __future__ import annotations

import pytest

from bac_common.sexp import SexpError
from bac_kicad_common.library import find_symbol_libraries, read_symbol_library, symbol_file_name

HEAD = '(kicad_symbol_lib\n\t(version 20251024)\n\t(generator "kicad_symbol_editor")\n'


def lib(*names: str) -> str:
    return HEAD + "".join(f'\t(symbol "{n}"\n\t\t(property "Value" "{n}")\n\t)\n' for n in names) + ")\n"


def test_both_forms_read_the_same_symbols(tmp_path):
    packed = tmp_path / "a.kicad_sym"
    packed.write_text(lib("#unused X", "bac R"), encoding="utf-8")
    folder = tmp_path / "b.kicad_symdir"
    folder.mkdir()
    for name in ("#unused X", "bac R"):
        (folder / symbol_file_name(name)).write_text(lib(name), encoding="utf-8")
    (folder / "~bac R.kicad_sym").write_text(lib("bac R"), encoding="utf-8")  # a backup KiCad left
    one, two = read_symbol_library(packed), read_symbol_library(folder)
    assert one.packed and not two.packed and two.name == "b" and len(two.files) == 2
    assert [n.value(1) for _, n in one.symbols()] == [n.value(1) for _, n in two.symbols()] == ["#unused X", "bac R"]
    assert [f.path.name for f, _ in two.symbols()] == ["#unused X.kicad_sym", "bac R.kicad_sym"]


def test_a_name_twice_in_a_folder_or_a_foreign_file_is_refused(tmp_path):
    folder = tmp_path / "b.kicad_symdir"
    folder.mkdir()
    (folder / "one.kicad_sym").write_text(lib("bac R"), encoding="utf-8")
    (folder / "two.kicad_sym").write_text(lib("bac R"), encoding="utf-8")
    with pytest.raises(SexpError, match="also in one.kicad_sym"):
        read_symbol_library(folder)
    (folder / "two.kicad_sym").write_text('(footprint "R")\n', encoding="utf-8")
    with pytest.raises(SexpError, match="not a kicad_symbol_lib"):
        read_symbol_library(folder)


def test_libraries_are_found_once_each(tmp_path):
    (tmp_path / "symbols/b.kicad_symdir").mkdir(parents=True)
    (tmp_path / "symbols/b.kicad_symdir/R.kicad_sym").write_text(lib("R"), encoding="utf-8")
    (tmp_path / "symbols/a.kicad_sym").write_text(lib("A"), encoding="utf-8")
    (tmp_path / "symbols/~a.kicad_sym").write_text(lib("A"), encoding="utf-8")
    (tmp_path / ".history/old.kicad_sym").parent.mkdir()
    (tmp_path / ".history/old.kicad_sym").write_text(lib("A"), encoding="utf-8")
    assert [p.relative_to(tmp_path).as_posix() for p in find_symbol_libraries(tmp_path)] == [
        "symbols/a.kicad_sym",
        "symbols/b.kicad_symdir",
    ]


def test_symbol_file_names_are_the_names_as_they_are():
    assert symbol_file_name("#unused ADI LT3045HMSE") == "#unused ADI LT3045HMSE.kicad_sym"
    for bad in ("a/b", "x:y", "", ".."):
        with pytest.raises(ValueError):
            symbol_file_name(bad)

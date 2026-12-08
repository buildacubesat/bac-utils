# SPDX-License-Identifier: MIT
"""Where things are in KiCad library files: suffixes, containers, names, prefixes."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from bac_common.errors import UsageError
from bac_common.sexp import Node, SexpError, parse_file

__all__ = [
    "SYMBOL_SUFFIX",
    "FOOTPRINT_SUFFIX",
    "SCHEMATIC_SUFFIX",
    "SYMDIR_SUFFIX",
    "LIBRARY_SUFFIXES",
    "SymbolFile",
    "SymbolLibrary",
    "find_symbol_libraries",
    "read_symbol_library",
    "symbol_file_name",
    "REF_PREFIX_RE",
    "find_files",
    "library_name",
    "containers",
    "symbol_name",
    "reference_prefix",
]

SYMBOL_SUFFIX = ".kicad_sym"
FOOTPRINT_SUFFIX = ".kicad_mod"
SCHEMATIC_SUFFIX = ".kicad_sch"
SYMDIR_SUFFIX = ".kicad_symdir"
LIBRARY_SUFFIXES = (SYMBOL_SUFFIX, FOOTPRINT_SUFFIX)

REF_PREFIX_RE = re.compile(r"^#?([A-Za-z]+)")
# Characters KiCad escapes when it names a symbol's file in a .kicad_symdir; a name with one is refused.
_UNSAFE_FILE_CHARS = set('/\\:"<>|?*{}')


@dataclass(slots=True)
class SymbolFile:
    """One ``.kicad_sym`` file as read: the packed library, or one symbol's file in a ``.kicad_symdir``."""

    path: Path
    text: str
    root: Node


@dataclass(slots=True)
class SymbolLibrary:
    """A symbol library in either form: a packed ``.kicad_sym`` file or a ``.kicad_symdir`` folder."""

    path: Path
    files: list[SymbolFile]
    packed: bool  # one file, as read; False for a folder

    @property
    def name(self) -> str:
        return self.path.stem

    def symbols(self) -> Iterator[tuple[SymbolFile, Node]]:
        """Every top-level symbol with the file it lives in, in file order."""
        for file in self.files:
            for node in file.root.children("symbol"):
                yield file, node


def find_symbol_libraries(folder: Path) -> list[Path]:
    """Every symbol library under ``folder``: ``.kicad_symdir`` folders, and ``.kicad_sym`` files outside them.

    Hidden folders, backups (``~``) and autosaves are skipped.
    """
    found: list[Path] = []
    for path in sorted(folder.rglob("*")):
        parts = path.relative_to(folder).parts
        if any(part.startswith(".") for part in parts) or path.name.startswith(("~", "_autosave")):
            continue
        if any(part.endswith(SYMDIR_SUFFIX) for part in parts[:-1]):
            continue  # a symbol's file inside a library already found
        if path.is_symlink():
            continue
        if (path.is_dir() and path.suffix == SYMDIR_SUFFIX) or (path.is_file() and path.suffix == SYMBOL_SUFFIX):
            found.append(path)
    return found


def read_symbol_library(path: Path) -> SymbolLibrary:
    """Read a packed ``.kicad_sym`` or every ``.kicad_sym`` directly inside a ``.kicad_symdir``.

    Raises ``SexpError`` for a file that is no symbol library or a symbol name twice in a folder.
    """
    packed = not path.is_dir()
    if not packed:
        paths = sorted(p for p in path.glob("*" + SYMBOL_SUFFIX) if p.is_file() and not p.name.startswith("~"))
    else:
        paths = [path]
    files: list[SymbolFile] = []
    seen: dict[str, Path] = {}
    for file in paths:
        text, root = parse_file(file)
        if root.head != "kicad_symbol_lib":
            raise SexpError(f"{file}: not a kicad_symbol_lib file (head is {root.head!r})")
        for node in root.children("symbol"):
            name = node.value(1)
            if name in seen and seen[name] != file:
                raise SexpError(f"{file}: symbol {name!r} is also in {seen[name].name}")
            seen[name] = file
        files.append(SymbolFile(file, text, root))
    return SymbolLibrary(path, files, packed)


def symbol_file_name(name: str) -> str:
    """The file KiCad keeps a symbol in inside a ``.kicad_symdir``: the name as it is plus ``.kicad_sym``.

    Raises ``ValueError`` for a name KiCad would escape (``/``, ``:``, ``*`` …), which this does not imitate.
    """
    bad = sorted(set(name) & _UNSAFE_FILE_CHARS)
    if not name or bad or name in (".", ".."):
        detail = f" ({''.join(bad)})" if bad else ""
        raise ValueError(f"symbol name {name!r} is no file name KiCad keeps as it is{detail}")
    return name + SYMBOL_SUFFIX


def find_files(roots: Iterable[Path], suffixes: tuple[str, ...] = LIBRARY_SUFFIXES) -> list[Path]:
    """Library files from files or directories (searched recursively), sorted and de-duplicated."""
    out: dict[Path, Path] = {}
    for root in roots:
        root = root.expanduser()
        if root.is_file():
            if root.suffix not in suffixes:
                raise UsageError(f"Not a KiCad library file: {root}", "Expected " + " or ".join(suffixes) + ".")
            out.setdefault(root.resolve(), root)
        elif root.is_dir():
            for suffix in suffixes:
                for path in sorted(root.rglob(f"*{suffix}")):
                    if path.is_file():
                        out.setdefault(path.resolve(), path)
        else:
            raise UsageError(f"No such file or directory: {root}")
    return [out[key] for key in sorted(out)]


def library_name(path: Path) -> str:
    """The library a file belongs to.

    Files inside a ``.kicad_symdir`` or ``.pretty`` directory belong to the
    library that directory names; a packed ``.kicad_sym`` outside one is a
    library of its own, named after the file.
    """
    parent = path.parent.name
    for suffix in (".kicad_symdir", ".pretty"):
        if parent.endswith(suffix):
            return parent[: -len(suffix)]
    if path.suffix == SYMBOL_SUFFIX:
        return path.stem
    return parent


def symbol_name(node: Node, fallback: str = "") -> str:
    return node.value(1) or fallback


def containers(path: Path, root: Node) -> tuple[str, list[tuple[Node, str]]]:
    """``(target, [(container, name), …])`` – the nodes that carry properties in this file.

    A symbol library holds one container per top-level symbol (sub-unit
    symbols nested inside carry no properties); a footprint file is one
    container.
    """
    if path.suffix == SYMBOL_SUFFIX:
        if root.head != "kicad_symbol_lib":
            raise SexpError(f"{path}: not a kicad_symbol_lib file (head is {root.head!r})")
        return "symbol", [(sym, symbol_name(sym, path.stem)) for sym in root.children("symbol")]
    if path.suffix == FOOTPRINT_SUFFIX:
        if root.head != "footprint":
            raise SexpError(f"{path}: not a footprint file (head is {root.head!r})")
        return "footprint", [(root, symbol_name(root, path.stem))]
    raise UsageError(f"{path}: unsupported extension {path.suffix!r}")


def reference_prefix(reference: str) -> str:
    """``R`` from ``R``, ``U`` from ``U12``, ``PWR`` from ``#PWR``; ``""`` when there is none."""
    m = REF_PREFIX_RE.match(reference)
    return m.group(1) if m else ""

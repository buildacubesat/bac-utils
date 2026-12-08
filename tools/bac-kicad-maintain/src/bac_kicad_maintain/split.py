# SPDX-License-Identifier: MIT
"""``split-library``: the packed symbol library becomes a ``.kicad_symdir``, and every sym-lib-table follows.

KiCad 10 keeps a symbol library either as one ``.kicad_sym`` file or as a
``.kicad_symdir`` folder with one file per symbol, so a diff names the
symbols that changed. :func:`plan_split` finds the folder the packed library
becomes, every ``sym-lib-table`` that points at it (projects, templates, the
showcase projects, KiCad's global table) with the edit that keeps each
nickname, and the other text files that name the file. :func:`convert` runs
``kicad-cli sym upgrade`` into the folder and checks that every symbol
arrived with its fields, units and pins. The CLI rewrites the tables, runs
the audit against the folder and compares it with the audit before; only an
identical report removes the packed file.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from bac_common.errors import BacError, ExternalToolError, UsageError
from bac_common.sexp import Node, SexpError, parse_file, quoted
from bac_kicad_common.library import SYMBOL_SUFFIX, SYMDIR_SUFFIX, read_symbol_library

from .audit import LIB_VAR, Finding, Report, _properties, _same
from .maintain import SKIP_DIRS, Patches

__all__ = [
    "TABLE",
    "SplitPlan",
    "TableEdit",
    "compare_reports",
    "convert",
    "find_kicad_cli",
    "global_table",
    "plan_split",
]

TABLE = "sym-lib-table"
KICAD_VERSION = "10.0"
MENTION_SUFFIXES = {".md", ".txt", ".toml", ".yaml", ".yml", ".json", ".csv", ".py", ".sh"}
MENTION_MAX_BYTES = 2_000_000
CONVERT_TIMEOUT_S = 600
_VAR_RE = re.compile(r"\$\{([A-Za-z0-9_]+)\}")
_MACOS_CLI = Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")


@dataclass(slots=True)
class TableEdit:
    """One sym-lib-table whose entries for the packed library point at the folder instead."""

    path: Path
    original: str
    text: str
    nicknames: list[str]
    is_global: bool = False


@dataclass(slots=True)
class SplitPlan:
    root: Path
    library: Path  # resources/kicad-libraries
    packed: Path
    target: Path
    symbols: int
    tables: list[TableEdit] = field(default_factory=list)
    unresolved: list[tuple[Path, str, str]] = field(default_factory=list)  # (table, nickname, uri) not rewritten
    mentions: list[Path] = field(default_factory=list)
    global_searched: list[Path] = field(default_factory=list)  # where KiCad's global table was looked for


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------


def global_table(explicit: Path | None) -> tuple[Path | None, list[Path]]:
    """KiCad 10's global sym-lib-table: the one given, or the first in KiCad's config folders.

    ``KICAD_CONFIG_HOME`` first, then the platform's own folder, then the XDG one and the Flatpak's.
    """
    if explicit is not None:
        explicit = explicit.expanduser()
        if not explicit.is_file():
            raise UsageError(f"No sym-lib-table at {explicit}.", "Pass the file itself to --global-table.")
        return explicit, [explicit]
    home = Path.home()
    xdg = Path(os.environ["XDG_CONFIG_HOME"]) if os.environ.get("XDG_CONFIG_HOME") else home / ".config"
    folders: list[Path] = []
    if config_home := os.environ.get("KICAD_CONFIG_HOME"):
        folders.append(Path(config_home))
    if sys.platform == "darwin":
        folders.append(home / "Library" / "Preferences" / "kicad")
    elif appdata := os.environ.get("APPDATA"):
        folders.append(Path(appdata) / "kicad")
    folders += [xdg / "kicad", home / ".var" / "app" / "org.kicad.KiCad" / "config" / "kicad"]
    candidates = [folder / KICAD_VERSION / TABLE for folder in folders]
    return next((c for c in candidates if c.is_file()), None), candidates


def _resolve(uri: str, folder: Path, library: Path) -> Path | None:
    """A table URI as a path: ``${BAC_LIB_DIR}`` is the library root, ``${KIPRJMOD}`` the table's folder."""
    names = {m.group(1) for m in _VAR_RE.finditer(uri)}
    if names - {LIB_VAR, "KIPRJMOD"}:
        return None
    text = uri.replace("${" + LIB_VAR + "}", library.as_posix()).replace("${KIPRJMOD}", folder.as_posix())
    path = Path(text).expanduser()
    return path if path.is_absolute() else folder / path


def _skipped(part: str) -> bool:
    return part in SKIP_DIRS or part.startswith(".") or part.endswith("-backups")


def _walk(root: Path):
    for directory, names, files in os.walk(root, followlinks=False):
        names[:] = sorted(n for n in names if not _skipped(n))
        for name in sorted(files):
            yield Path(directory) / name


def _plan_table(path: Path, plan: SplitPlan, *, is_global: bool) -> None:
    try:
        text, root = parse_file(path)
    except SexpError as exc:
        raise BacError(f"{path}: {exc.message}") from None
    except OSError as exc:
        raise BacError(f"Cannot read {path}", exc.strerror or str(exc)) from None
    patches = Patches(text)
    nicknames: list[str] = []
    for lib in root.children("lib"):
        name, uri = lib.child("name"), lib.child("uri")
        if name is None or uri is None:
            continue
        nickname, where = name.value(1), uri.value(1)
        resolved = _resolve(where, path.parent, plan.library)
        if resolved is not None and _same(resolved, plan.packed) and where.endswith(SYMBOL_SUFFIX):
            patches.replace(uri.atoms()[1], quoted(where[: -len(SYMBOL_SUFFIX)] + SYMDIR_SUFFIX))
            nicknames.append(nickname)
        elif resolved is None and where.replace("\\", "/").endswith("/" + plan.packed.name):
            plan.unresolved.append((path, nickname, where))  # another variable: maybe ours, not ours to guess
    if patches.count:
        plan.tables.append(TableEdit(path, text, patches.render(), nicknames, is_global))


def plan_split(root: Path, library: Path, packed: Path, *, global_path: Path | None, search_global: bool) -> SplitPlan:
    """What ``split-library`` does to the repository under ``root``; reads, writes nothing."""
    try:
        symbols = sum(1 for _ in read_symbol_library(packed).symbols())
    except SexpError as exc:
        raise BacError(exc.message) from None
    root, library, packed = root.resolve(), library.resolve(), packed.resolve()  # relative URIs need these absolute
    plan = SplitPlan(root, library, packed, packed.with_suffix(SYMDIR_SUFFIX), symbols)
    for path in _walk(root):
        if path.name == TABLE:
            _plan_table(path, plan, is_global=False)
        elif path.suffix.lower() in MENTION_SUFFIXES and path != packed:
            try:
                if path.stat().st_size <= MENTION_MAX_BYTES and packed.name in path.read_text(
                    encoding="utf-8", errors="replace"
                ):
                    plan.mentions.append(path)
            except OSError:
                continue
    if search_global:
        found, plan.global_searched = global_table(global_path)
        if found is not None and not any(_same(found, t.path) for t in plan.tables):
            _plan_table(found, plan, is_global=True)
    return plan


# ---------------------------------------------------------------------------
# Converting
# ---------------------------------------------------------------------------


def find_kicad_cli(explicit: str | None) -> str | None:
    """The kicad-cli to convert with: the one given (``None`` when it is no executable), on PATH, or in the
    macOS application bundle."""
    if explicit:
        return shutil.which(str(Path(explicit).expanduser()))
    found = shutil.which("kicad-cli")
    if found:
        return found
    return str(_MACOS_CLI) if _MACOS_CLI.is_file() else None


def command(kicad_cli: str, plan: SplitPlan) -> list[str]:
    """``kicad-cli sym upgrade``: a trailing separator on ``--output`` makes it write one file per symbol."""
    return [kicad_cli, "sym", "upgrade", "--force", "--output", str(plan.target) + os.sep, str(plan.packed)]


def _drop_if_empty(folder: Path) -> None:
    try:
        folder.rmdir()  # only an empty folder goes
    except OSError:
        pass


def _count(node: Node, head: str) -> int:
    total = 0
    for item in node.items:
        if isinstance(item, Node):
            total += (item.head == head) + _count(item, head)
    return total


def _shape(node: Node) -> tuple[dict[str, str], int, int]:
    """What must survive the conversion: the fields, the unit symbols and the pins."""
    return _properties(node), len(node.children("symbol")), _count(node, "pin")


def convert(plan: SplitPlan, kicad_cli: str) -> list[str]:
    """Write the folder with kicad-cli; returns the symbols that did not arrive as they were (empty: all did)."""
    try:
        plan.target.mkdir()
    except OSError as exc:
        raise BacError(f"Cannot create {plan.target}", exc.strerror or str(exc)) from None
    argv = command(kicad_cli, plan)
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=CONVERT_TIMEOUT_S, check=False)
        if done.returncode != 0:
            tail = "\n".join((done.stderr or done.stdout or "").strip().splitlines()[-5:])
            raise ExternalToolError(f"kicad-cli sym upgrade exited with {done.returncode}.", tail)
    except BaseException as exc:
        _drop_if_empty(plan.target)  # nothing written: the folder must not block the next run
        if isinstance(exc, subprocess.TimeoutExpired):
            raise ExternalToolError(f"kicad-cli did not finish within {CONVERT_TIMEOUT_S} s.") from None
        if isinstance(exc, OSError):
            raise ExternalToolError(f"Cannot run {kicad_cli}", exc.strerror or str(exc)) from None
        raise
    try:
        before = {node.value(1): _shape(node) for _, node in read_symbol_library(plan.packed).symbols()}
        after = {node.value(1): _shape(node) for _, node in read_symbol_library(plan.target).symbols()}
    except SexpError as exc:
        return [exc.message]
    problems = [f"{name!r} is missing from the folder" for name in sorted(before.keys() - after.keys())]
    problems += [f"{name!r} is in the folder but not in the file" for name in sorted(after.keys() - before.keys())]
    for name in sorted(before.keys() & after.keys()):
        if before[name] != after[name]:
            problems.append(f"{name!r} changed (fields, units or pins)")
    return problems


# ---------------------------------------------------------------------------
# The audit before and after
# ---------------------------------------------------------------------------


def _rows(report: Report) -> set[tuple[str, str, str, str, str]]:
    return {(name, f.kind, f.subject, f.detail, f.where) for name, items in report.sections() for f in items}


def compare_reports(before: Report, after: Report) -> list[str]:
    """How the audit against the folder differs from the audit against the file; empty: not at all."""
    out = [f"new: {_line(r)}" for r in sorted(_rows(after) - _rows(before))]
    out += [f"gone: {_line(r)}" for r in sorted(_rows(before) - _rows(after))]
    for key in sorted(before.counts.keys() | after.counts.keys()):
        if before.counts.get(key) != after.counts.get(key):
            out.append(f"{key}: {before.counts.get(key)} before, {after.counts.get(key)} after")
    return out


def _line(row: tuple[str, str, str, str, str]) -> str:
    finding = Finding(*row[1:])
    where = f" ({finding.where})" if finding.where else ""
    return f"{row[0]}: {finding.kind} {finding.subject} – {finding.detail}{where}"

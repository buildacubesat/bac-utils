# SPDX-License-Identifier: MIT
"""The board's own checkout: where its part catalogs and its KiCad library come from.

A release runs from a worktree of the tagged state. Its BOM must come from that
worktree's catalogs and its footprints and 3D models from that worktree's library,
not from the main checkout the config file or KiCad's settings name.
:func:`checkout_root` finds the checkout (a folder with ``.git``, a file in a
worktree); :func:`catalog_dirs` resolves relative ``[catalog]`` paths against it
and names absolute ones outside it; :func:`library_env` points ``BAC_LIB_DIR``
at its ``resources/kicad-libraries`` for every external program.
"""

from __future__ import annotations

from pathlib import Path

from bac_common.errors import ConfigError

__all__ = ["LIBRARY", "LIB_VAR", "catalog_dirs", "checkout_root", "library_env"]

LIB_VAR = "BAC_LIB_DIR"
LIBRARY = Path("resources") / "kicad-libraries"


def checkout_root(path: Path) -> Path | None:
    """The nearest folder at or above ``path`` with a ``.git`` folder or file; ``None`` outside a checkout."""
    here = path.resolve()
    for folder in (here, *here.parents):
        if (folder / ".git").exists():
            return folder
    return None


def catalog_dirs(dirs: tuple[Path | None, ...], board: Path) -> tuple[tuple[Path | None, ...], list[str]]:
    """The catalog folders for the board in ``board``, and a note per folder outside its checkout.

    A relative folder resolves against the board's checkout; outside a checkout it is a ``ConfigError``.
    """
    root = checkout_root(board)
    resolved: list[Path | None] = []
    notes: list[str] = []
    for folder in dirs:
        if folder is None:
            resolved.append(None)
            continue
        folder = folder.expanduser()
        if not folder.is_absolute():
            if root is None:
                raise ConfigError(
                    f"The [catalog] path {folder} is relative, and {board} is in no git checkout.",
                    "Give the catalogs as absolute paths, or run the board from its checkout.",
                )
            resolved.append(root / folder)
            continue
        resolved.append(folder)
        if root is not None and not folder.resolve().is_relative_to(root):
            notes.append(f"Catalog {folder} is outside the board's checkout {root}")
    return tuple(resolved), notes


def library_env(board: Path) -> dict[str, str]:
    """``BAC_LIB_DIR`` for the board's checkout, when it has ``resources/kicad-libraries``; empty otherwise."""
    root = checkout_root(board)
    if root is None or not (root / LIBRARY).is_dir():
        return {}
    return {LIB_VAR: str(root / LIBRARY)}

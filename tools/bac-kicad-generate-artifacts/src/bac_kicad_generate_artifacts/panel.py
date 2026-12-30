# SPDX-License-Identifier: MIT
"""The panel project KiKit makes of a board: finding the preset, naming the panel, running ``kikit panelize``.

The preset is the JSON file KiKit saves, kept beside the board. The panel goes into its own project folder
next to the board's, ``<base>-panelized-<N>x<M>/``, as the four files KiKit writes. KiKit runs in the work
folder first, so a panel that fails leaves the one of the last run as it is.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from bac_common.errors import ConfigError, ExternalToolError

from .checkout import checkout_root
from .runner import Runner

__all__ = ["AUTO", "Preset", "find_kikit", "find_preset", "panelize", "read_preset"]

AUTO = "auto"
PRESET_GLOB = "*panel*kikit*.json"
SUFFIXES = (".kicad_pro", ".kicad_pcb", ".kicad_dru", ".kicad_prl")  # what KiKit writes
_SIZE = re.compile(r"(?<![0-9A-Za-z])(\d+)x(\d+)(?![0-9A-Za-z])")
# Fixed ids and a fixed hash seed: the same board and preset give the same files, so git shows only real changes.
KIKIT_ARGS = ("--debug", "deterministic: true")
KIKIT_ENV = {"PYTHONHASHSEED": "0"}


@dataclass(frozen=True)
class Preset:
    path: Path
    size: str  # 5x5, as the file's name says it, else rows x columns of the layout
    boards: int


def find_preset(kicad_dir: Path, board: Path) -> Path:
    """The one ``*panel*kikit*.json`` in the project folder, the board folder or the nearest folder above.

    The search ends at the checkout, or one above the board folder outside of one, so that boards may share
    a preset kept above them. Several in one folder are an error that names them.
    """
    root = checkout_root(kicad_dir)
    folders = [kicad_dir]
    folder = board
    while True:
        folders.append(folder)
        if folder == root or folder == folder.parent or (root is None and folder == board.parent):
            break
        folder = folder.parent
    for folder in folders:
        hits = sorted(folder.glob(PRESET_GLOB))
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise ConfigError(
                f"Several panel presets in {folder.name}/: {', '.join(h.name for h in hits)}.",
                "Name one: --panel FILE.",
            )
    raise ConfigError(
        f"No panel preset ({PRESET_GLOB}) beside the board or above it.", "Name the KiKit preset: --panel FILE."
    )


def read_preset(path: Path) -> Preset:
    """The preset's panel size; a file name and a layout that disagree on it are an error."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"Cannot read the panel preset {path.name}.", str(exc)) from exc
    try:
        data = json.loads(text)
    except ValueError:  # KiKit also takes comments in the file; then only the name tells the size
        data = {}
    layout = data.get("layout") if isinstance(data, dict) else None
    rows = cols = None
    if isinstance(layout, dict) and layout.get("type", "grid") == "grid":
        rows, cols = (str(layout.get(key, 1)) for key in ("rows", "cols"))
    named = _SIZE.search(path.stem)
    if named:
        boards = int(named.group(1)) * int(named.group(2))
        if rows and cols and rows.isdigit() and cols.isdigit() and int(rows) * int(cols) != boards:
            raise ConfigError(
                f"The preset {path.name} lays out {rows} rows of {cols} boards, its name says {named.group(0)}.",
                "Rename the preset or correct its layout.",
            )
        return Preset(path, f"{int(named.group(1))}x{int(named.group(2))}", boards)
    if rows and cols and rows.isdigit() and cols.isdigit():
        return Preset(path, f"{int(rows)}x{int(cols)}", int(rows) * int(cols))
    raise ConfigError(
        f"The preset {path.name} does not say how many boards the panel has.",
        "Put the size into its name: <board>-panel-5x5-kikit.json.",
    )


def find_kikit(configured: str) -> str:
    found = shutil.which(configured or "kikit")
    if found is None:
        raise ExternalToolError(
            f"KiKit not found: {configured or 'kikit'}.",
            "Install it for the Python that imports pcbnew, or set kikit in [panel] of the config.",
        )
    return found


def _kikit_error(output: str) -> str:
    """KiKit's own message out of what it printed; wxWidgets fills stderr with debug lines on every run."""
    lines = [x.strip() for x in output.splitlines() if x.strip() and ": Debug: " not in x]
    lines = [x for x in lines if x != "No output files produced"]
    for line in lines:
        if line.startswith("An error occurred: "):
            return line.removeprefix("An error occurred: ")
    return lines[-1] if lines else "no message"


def panelize(run: Runner, kikit: str, preset: Path, board: Path, target: Path, work: Path, *, project: str) -> None:
    """Write the panel of ``board`` into ``target/<target name>.kicad_*``, by way of ``work``.

    ``project`` names the board's project folder beside ``target``: 3D models kept in it are pointed there.
    """
    made = work / f"{target.name}.kicad_pcb"
    if not run.dry_run:
        if any(target.glob("~*.lck")):
            raise ExternalToolError(f"{target.name} is open in KiCad.", "Close it, then run again.")
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
    done = run(
        [kikit, "panelize", "--preset", str(preset), *KIKIT_ARGS, str(board), str(made)], check=False, env=KIKIT_ENV
    )
    if run.dry_run:
        return
    if done.returncode != 0 or not made.is_file():
        output = f"{done.stdout or ''}\n{done.stderr or ''}"
        raise ExternalToolError(f"KiKit failed: {_kikit_error(output)}", f"The panel is made from {preset.name}.")
    text = made.read_text(encoding="utf-8")
    moved = text.replace('(model "${KIPRJMOD}/', f'(model "${{KIPRJMOD}}/../{project}/')
    if moved != text:
        made.write_text(moved, encoding="utf-8")
    target.mkdir(parents=True, exist_ok=True)
    for suffix in SUFFIXES:
        source = made.with_suffix(suffix)
        if source.is_file():
            shutil.copyfile(source, target / source.name)

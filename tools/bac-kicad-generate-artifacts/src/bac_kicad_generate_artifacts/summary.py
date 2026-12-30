# SPDX-License-Identifier: MIT
"""The draft of a release summary, ``<board>/releases/<vXrY>.md``.

The headings are those of bac-design's ``templates/hardware/release-summary-template.md``. What the run knows
is filled in: names, date, links, the files, the BOM's counts. What only the author knows keeps the template's
[brackets]. Links are full URLs, because the text is shown outside the repository. The commit is the release
tag's: before the tag exists it stays open, as the summary cannot hold the hash of its own commit.
"""

from __future__ import annotations

import datetime as dt
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from .checkout import checkout_root
from .freeze import target_dir
from .project import Plan, board_dir

__all__ = ["Facts", "repo_url", "summary_md", "write_summary"]

ACRONYMS = {"adcs", "eps", "mcu", "rf", "sbc", "usb"}


@dataclass
class Facts:
    """What the stages of the run leave for the summary."""

    bom: str = ""  # the BOM stage's counts
    catalogs: dict[str, str] = field(default_factory=dict)  # catalog → version
    panel: str = ""  # 5x5


def _git(folder: Path, *args: str) -> str:
    """The output of a git query, empty when it fails or there is no git."""
    git = shutil.which("git")
    if git is None:
        return ""
    try:
        done = subprocess.run(  # noqa: S603 – a fixed program
            [git, "-C", str(folder), *args], capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def repo_url(remote: str) -> str:
    """The web address of a git remote, without credentials: ``git@host:a/b.git`` → ``https://host/a/b``."""
    m = re.fullmatch(r"(?:ssh|https?|git)://(?:[^@/]+@)?([^/:]+)(?::\d+)?/(.+?)(?:\.git)?/?", remote) or re.fullmatch(
        r"(?:[^@/]+@)?([^/:]+):(?!//)(.+?)(?:\.git)?/?", remote
    )
    return f"https://{m.group(1)}/{m.group(2)}" if m else ""


def _date(text: str | None) -> str:
    return text if text and re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) else dt.date.today().isoformat()


def _subsystem(name: str | None) -> str:
    if not name:
        return "[Subsystem]"
    if name == "bacbus":
        return "bacBus"
    return name.upper() if name in ACRONYMS else name.replace("-", " ").title()


def _next_revision(tag: str) -> str:
    m = re.fullmatch(r"(v[\d.]+r)(\d+)(?:\.\d+)*", tag)
    return f"{m.group(1)}{int(m.group(2)) + 1}" if m else "[vXrX+1]"


def _files(plan: Plan, facts: Facts) -> list[str]:
    out, base = plan.out_dir, plan.base

    def included(kind: str, there: bool) -> str:
        return f"Included ({kind})" if there else "Not Included"

    frozen = target_dir(plan.project.kicad_dir, plan.project.stem, "dev")
    lines = [
        f"* Gerbers, Drill and Centroid: {included('ZIP', any(out.glob(f'{base}-[0-9]*.zip')))}",
        f"* Schematics: {included('PDF', plan.schematic_pdf.is_file())}",
        f"* BOM: {included('CSV, HTML' if plan.ibom_html.is_file() else 'CSV', plan.bom_csv.is_file())}",
    ]
    if facts.bom:
        lines.append(f"    * Lines: {facts.bom}")
    if facts.catalogs:
        lines.append("    * Part catalogs: " + ", ".join(f"{k} v{v.lstrip('v')}" for k, v in facts.catalogs.items()))
    if facts.panel:
        lines.append(f"* Panel File: Included in release ({facts.panel})")
    return lines + [
        "* Ordering instructions: [Included (PCBWay: MD) | Not Included]",
        "* Sourcing instructions: [Included (DigiKey: URL) | Not Included]",
        "* Assembly instructions: [Included (PCBWay: MD) | Not Included]",
        f"* Pinout diagram: {included('WebP', plan.pinout_webp.is_file())}",
        f"* 3D Render: {included('WebP', plan.render_webp.is_file())}",
        f"* 3D Model: {included('STEP', plan.step_file.is_file())}",
        "* Frozen dev project: "
        + (f"[Included (ZIP), once {frozen.name}/ is zipped | Not Included]" if frozen.is_dir() else "Not Included"),
    ]


def summary_md(plan: Plan, facts: Facts) -> str:
    tag, kicad_dir = plan.tag, plan.project.kicad_dir
    release = plan.release_tag
    root = checkout_root(kicad_dir)
    repo = repo_url(_git(kicad_dir, "remote", "get-url", "origin")) or "<REPO_URL>"
    commit = _git(kicad_dir, "rev-parse", "--verify", "--quiet", f"refs/tags/{release}^{{commit}}") or "[hash]"
    where = quote(board_dir(kicad_dir).resolve().relative_to(root).as_posix()) if root else "[path]"
    tree = "tree" if repo.startswith("https://github.com/") else "src/tag"
    date = _date(plan.project.pcb_title.date)
    lines = [
        f"![3D Render]({repo}/releases/download/{release}/{plan.render_webp.name})",
        "",
        f"## {tag} – {date}",
        "",
        f"**Subsystem**: {_subsystem(plan.subsystem)}",
        "**Status**: `TESTING`",
        f"**Docs**: [bac.page/{release}](https://bac.page/{release})",
        "",
        "### Overview",
        "",
        "* [High-level description of what the board does. 1–3 sentences.]",
        "* [Key limitations or testing status relevant to this release.]",
        "",
        f"### Changes in {tag}",
        "",
    ]
    for kind in ("Added", "Changed", "Fixed", "Removed"):
        lines += [f"* {kind}:", f"    * [{kind} item]"]
    lines += [
        "",
        "### Manufacturing / Assembly",
        "",
        f"* Version: {tag}",
        "* Tested: [Yes | Yes (copper identical to vXrX) | No | Partially]",
        "* Notes:",
        "    * [Any notes relevant to manufacturing or testing status.]",
        "",
        "### Compatibility",
        "",
        "* [Compatible board or system.]",
        "* [Any known incompatibilities.]",
        "",
        "### Files in This Release",
        "",
        *_files(plan, facts),
        "",
        "### Version Control",
        "",
        f"* [Repo]({repo})",
        f"* [Commit `{commit[:10]}`]({repo}/commit/{commit})",
        f"* [Design files at this tag]({repo}/{tree}/{release}/{where})",
        "",
        "### Notes",
        "",
        "* ",
        "",
        "### Testing Progress, Bugs and Future Enhancements",
        "",
        f"### {tag} Test Report",
        "",
        "**Deferred**",
        "",
        "* [Open tests]",
        "",
        f"### {tag}.1 Hardware Patch",
        "",
        "* ",
        "",
        f"### {_next_revision(tag)} To-Do",
        "",
        "**Bug Fixes**",
        "",
        "* ",
        "",
        "**Enhancements**",
        "",
        "* ",
        "",
        "### Revision History",
        "",
        "| Version | Date | Summary |",
        "|---|---|---|",
        f"| {tag} | {date} | [Notes] |",
    ]
    return "\n".join(lines) + "\n"


def write_summary(path: Path, plan: Plan, facts: Facts) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as fh:  # never over a summary that exists
        fh.write(summary_md(plan, facts))

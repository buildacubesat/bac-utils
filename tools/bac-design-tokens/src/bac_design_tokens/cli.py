# SPDX-License-Identifier: MIT
"""bac-design-tokens – write every copy of the BAC design tokens from tokens.json.

Exit codes: 0 every copy current (or written), 1 a copy is stale under --check or a
target cannot be updated, 2 bad arguments.
"""

from __future__ import annotations

from pathlib import Path

from bac_common import cli as bac_cli
from bac_common import ui
from bac_common.errors import ConfigError

from . import __version__
from .build import find_root, render_css, render_materials, targets

TOOL = "bac-design-tokens"


def main() -> None:
    bac_cli.run(_main)


def _main(argv: list[str], debug: bool) -> int:
    parser = bac_cli.make_parser(
        TOOL,
        __version__,
        "Write tokens.css, the Rich colors and the notebook style cells from tokens.json.",
        examples=[
            "bac-design-tokens",
            "bac-design-tokens --check",
            "bac-design-tokens --export ../bac-docs/docs/stylesheets/tokens.css --self-hosted-fonts",
            "bac-design-tokens --export-materials materials.json",
        ],
        init=False,
        dry_run=False,
        env_file=False,
        config=False,
    )
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 if any copy is stale")
    parser.add_argument("--root", metavar="PATH", help="the bac-utils checkout (default: found from here)")
    parser.add_argument("--export", metavar="FILE", help="write only a copy of tokens.css to FILE (another repo)")
    parser.add_argument("--self-hosted-fonts", action="store_true", help="with --export: no Google Fonts imports")
    parser.add_argument("--export-materials", metavar="FILE", help="write only the material palette to FILE, as JSON")
    args = parser.parse_args(argv)

    if args.export and args.export_materials:
        raise ConfigError("--export and --export-materials are two runs.", "Each writes one file; run them in turn.")
    if args.export_materials:
        if args.self_hosted_fonts:
            raise ConfigError("--self-hosted-fonts needs --export FILE.", "The material palette has no fonts.")
        return _export(Path(args.export_materials).expanduser(), render_materials(), "--export-materials", args.check)
    if args.self_hosted_fonts and not args.export:
        raise ConfigError("--self-hosted-fonts needs --export FILE.", "The copies inside bac-utils keep the imports.")
    if args.export:
        css = render_css(font_imports=not args.self_hosted_fonts)
        return _export(Path(args.export).expanduser(), css, "--export", args.check)

    root = Path(args.root).resolve() if args.root else find_root(Path.cwd().resolve())
    stale = written = current = 0
    for target in targets(root):
        rel = target.path.relative_to(root)
        old = target.path.read_text(encoding="utf-8") if target.path.exists() else None
        new = target.wanted()
        if old == new:
            current += 1
            ui.dim(f"{rel} is current")
        elif args.check:
            stale += 1
            ui.fail(f"Stale: {ui.path(rel)}")
        else:
            target.path.write_text(new, encoding="utf-8")
            written += 1
            ui.ok(f"Written: {ui.path(rel)}")
    rows = [("Current", current), ("Stale" if args.check else "Written", stale if args.check else written)]
    ui.summary(rows)
    if stale:
        ui.error("Copies are out of date with tokens.json.", f"Run `{TOOL}` and commit the result.")
        return 1
    return 0


def _export(path: Path, new: str, flag: str, check: bool) -> int:
    """One copy outside the checkout: for a repository that takes the tokens as a file."""
    old = path.read_text(encoding="utf-8") if path.exists() else None
    if old == new:
        ui.dim(f"{path} is current")
        return 0
    if check:
        ui.fail(f"Stale: {ui.path(path)}")
        ui.error("The exported copy is out of date with tokens.json.", f"Run `{TOOL} {flag}` again and commit it.")
        return 1
    if not path.parent.is_dir():
        raise ConfigError(f"No such folder: {path.parent}", "Create it first; the tool writes the file only.")
    path.write_text(new, encoding="utf-8")
    ui.ok(f"Written: {ui.path(path)}")
    return 0

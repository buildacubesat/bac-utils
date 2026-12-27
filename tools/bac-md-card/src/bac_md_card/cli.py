# SPDX-License-Identifier: MIT
"""bac-md-card – Markdown as transparent UHD overlays for the devlog.

Exit codes: 0 written (or current), 1 a card failed or the bac-design checkout cannot be
found, 2 bad arguments.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from bac_design_export.cli import find_design, is_design
from bac_design_export.fonts import faces, font_face_css
from bac_design_export.render import tokens_css

from bac_common import cli as bac_cli
from bac_common import ui
from bac_common.errors import ConfigError, UsageError

from . import __version__
from .card import LAYOUTS, THEMES
from .diagrams import DiagramError
from .render import TOOL, output_dir, render, source_hash, with_diagrams, write


def main() -> None:
    bac_cli.run(_main)


DEFAULT_DESIGN = Path.home() / "bac" / "bac-design"


def _design(arg: str | None, source: Path) -> Path:
    """--design, else above or beside the Markdown file or the current folder, else BAC_DESIGN, else
    ~/bac/bac-design – so a file from anywhere (Downloads) and a start from Blender find it."""
    if arg:
        design = Path(arg).expanduser().resolve()
    else:
        env = os.environ.get("BAC_DESIGN")
        design = (
            find_design(source.parent)
            or find_design(Path.cwd().resolve())
            or (Path(env).expanduser() if env else None)
            or DEFAULT_DESIGN
        )
    if not is_design(design):
        raise ConfigError(
            "No bac-design checkout found (the fonts come from it).", "Pass --design PATH or set BAC_DESIGN."
        )
    return design


def _card(source: Path, layout: str, theme: str, out: Path, styles: tuple[str, str], fonts: Path, force: bool) -> str:
    text = source.read_text(encoding="utf-8")
    manifest = out / "card.json"
    if not force and manifest.is_file():
        try:
            if json.loads(manifest.read_text(encoding="utf-8")).get("source_hash") == source_hash(text, layout, theme):
                return "current"
        except (OSError, ValueError):
            pass
    started = time.monotonic()
    try:
        drawn = with_diagrams(text, layout, theme, fonts, source.parent)
    except DiagramError as exc:
        raise ConfigError(str(exc)) from exc
    images = render(drawn, source.parent, layout, theme, *styles)
    result = write(images, out, source=source, text=text, layout=layout, theme=theme)
    return f"{len(result['pages'])} page(s) in {time.monotonic() - started:.1f} s"


def _main(argv: list[str], debug: bool) -> int:
    parser = bac_cli.make_parser(
        TOOL,
        __version__,
        "Render Markdown as transparent UHD overlays for the devlog.",
        list_help="print the layouts and exit",
        examples=[
            "bac-md-card notes.md",
            "bac-md-card specs.md --layout right --theme light",
            "bac-md-card supporters.md --layout credits --watch",
        ],
        init=False,
        env_file=False,
        config=False,
    )
    parser.add_argument("source", metavar="FILE", help="the Markdown file")
    parser.add_argument(
        "--layout",
        choices=LAYOUTS,
        default="full",
        metavar="L",
        help=(
            "full, left, right (the card beside a window for video), credits (a column that rises in "
            "and scrolls) or credits-left, credits-right (a card on half the frame) (default: full)"
        ),
    )
    parser.add_argument("--theme", choices=THEMES, default="dark", metavar="T", help="dark or light (default: dark)")
    parser.add_argument("--design", metavar="PATH", help="the bac-design checkout (default: found from the file)")
    parser.add_argument(
        "-o", "--out-dir", metavar="DIR", help="where to write (default: <file>.cards/<layout>-<theme>)"
    )
    parser.add_argument("--force", action="store_true", help="render even when the images are current")
    parser.add_argument("--watch", action="store_true", help="render again whenever the file changes; Ctrl+C stops")
    args = parser.parse_args(argv)
    if args.list:
        print("\n".join(LAYOUTS))
        return 0

    source = Path(args.source).resolve()
    if not source.is_file():
        raise UsageError(f"No file {args.source}.")
    out = Path(args.out_dir).resolve() if args.out_dir else output_dir(source, args.layout, args.theme)
    design = _design(args.design, source)
    ui.opening(TOOL, __version__, f"{source.name} → {out} ({args.layout}, {args.theme})")
    if args.dry_run:
        ui.dim("dry run: nothing written")
        return 0
    with ui.spinner("Preparing the fonts"):
        styles = (font_face_css(faces(design / "fonts")), tokens_css())

    ui.ok(f"{source.name}: {_card(source, args.layout, args.theme, out, styles, design / 'fonts', args.force)}")
    if not args.watch:
        return 0
    ui.dim("Watching for changes – Ctrl+C stops")
    seen = source.stat().st_mtime
    try:
        while True:
            time.sleep(0.5)
            now = source.stat().st_mtime
            if now != seen:
                seen = now
                try:
                    ui.ok(
                        f"{source.name}: {_card(source, args.layout, args.theme, out, styles, design / 'fonts', False)}"
                    )
                except Exception as exc:  # keep watching after a bad edit
                    ui.fail(f"{source.name}: {exc}")
    except KeyboardInterrupt:
        return 0

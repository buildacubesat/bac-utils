# SPDX-License-Identifier: MIT
"""D2 diagrams in a card.

A fenced ``d2`` block becomes a picture in the BAC fonts and colors. The ``d2`` program (one binary,
https://d2lang.com) compiles it to SVG; resvg rasterizes that, as WeasyPrint cannot draw D2's output. A diagram with
``steps`` shows one board per page: the page it sits on is repeated, the diagram a step further each
time, so it builds up through the pages the edit already cuts between.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from bac_design_export.fonts import cache_dir, faces

ZOOM = 4.0  # the most a diagram is enlarged: D2 draws labels at 16 px, so 64 px, for video
PAD = 8  # D2 pixels around the diagram, so strokes at the edge are not cut
SHARE = 0.62  # the most of the card's height a diagram takes

# D2's theme slots (https://d2lang.com/tour/themes): N1 text … N7 background, B1 strokes, B4–B6 fills
PALETTES = {
    "dark": {
        **{"N1": "#FFFFFF", "N2": "#E5E5E5", "N3": "#A9A8A6", "N4": "#858483", "N5": "#353433"},
        **{"N6": "#2F2E2D", "N7": "#1F1E1D", "B1": "#E5E5E5", "B2": "#E5E5E5", "B3": "#A9A8A6"},
        **{"B4": "#353433", "B5": "#2F2E2D", "B6": "#282726"},
        **{"AA2": "#F7D400", "AA4": "#353433", "AA5": "#2F2E2D", "AB4": "#353433", "AB5": "#2F2E2D"},
    },
    "light": {
        **{"N1": "#1F1F1F", "N2": "#3F3F3F", "N3": "#6D6D6D", "N4": "#8A8A8A", "N5": "#E6E6E6"},
        **{"N6": "#F1F1F1", "N7": "#F4F1EA", "B1": "#3F3F3F", "B2": "#3F3F3F", "B3": "#6D6D6D"},
        **{"B4": "#E6E6E6", "B5": "#F1F1F1", "B6": "#FFFFFF"},
        **{"AA2": "#F7D400", "AA4": "#E6E6E6", "AA5": "#F1F1F1", "AB4": "#E6E6E6", "AB5": "#F1F1F1"},
    },
}
# D2's font slots, the face of the BAC fonts each one gets, and its name for resvg
SLOTS = {
    "regular": ("fontRegular", 400, "normal", "BAC Diagram Regular"),
    "italic": ("fontItalic", 400, "italic", "BAC Diagram Italic"),
    "semibold": ("fontSemibold", 600, "normal", "BAC Diagram Semibold"),
    "bold": ("fontBold", 700, "normal", "BAC Diagram Bold"),
}
OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*([\w+-]*)\s*$")
RULE = re.compile(r"^ {0,3}([-*_])( *\1){2,} *$")
SETUP = "D2 diagrams need the d2 program on the PATH (https://d2lang.com, one binary); BAC_D2 names another place"


class DiagramError(ValueError):
    """A d2 block that does not compile, or a missing D2 install."""


def split_pages(body: str) -> list[list[tuple[str, str]]]:
    """The body as pages (split at thematic breaks) of ("text", …) and ("d2", source) parts.
    Other fenced blocks stay text, with whatever is inside them."""
    pages: list[list[tuple[str, str]]] = [[]]
    text: list[str] = []
    fence = None  # (marker, is d2, lines)
    previous = ""

    def flush():
        if text:
            pages[-1].append(("text", "\n".join(text)))
            text.clear()

    for line in body.split("\n"):
        if fence:
            marker, is_d2, lines = fence
            closing = line.strip().startswith(marker) and set(line.strip()) == {marker[0]}
            if closing:
                if is_d2:
                    pages[-1].append(("d2", "\n".join(lines)))
                else:
                    text.append(line)
                fence = None
            elif is_d2:
                lines.append(line)
            else:
                text.append(line)
        elif (match := OPEN.match(line)) is not None:
            is_d2 = match.group(2).lower() == "d2"
            if is_d2:
                flush()
            else:
                text.append(line)
            fence = (match.group(1), is_d2, [])
        elif RULE.match(line) and not (line.strip()[0] == "-" and previous.strip()):  # not a setext underline
            flush()
            pages.append([])
        else:
            text.append(line)
        previous = line
    if fence and fence[1]:
        pages[-1].append(("d2", "\n".join(fence[2])))
    flush()
    return pages


def step_pages(pages: list[list[tuple[str, object]]]) -> list[list[tuple[str, object]]]:
    """Each page once per board of its longest diagram: ("d2", [boards]) parts become ("board", one),
    a shorter diagram stays on its last board."""
    out = []
    for parts in pages:
        count = max((len(p) for kind, p in parts if kind == "d2"), default=1)
        for i in range(max(1, count)):
            out.append([(kind, p) if kind == "text" else ("board", p[min(i, len(p) - 1)]) for kind, p in parts])
    return out


def d2_program() -> str | None:
    """The d2 binary: BAC_D2, then PATH, then ~/.local/bin (Blender's Flatpak may not have it on PATH)."""
    named = os.environ.get("BAC_D2")
    if named:
        return named if Path(named).is_file() else None
    local = Path.home() / ".local" / "bin" / "d2"
    return shutil.which("d2") or (str(local) if local.is_file() else None)


def diagram_fonts(fonts: Path) -> dict[str, Path]:
    """The BAC faces for D2's four font slots, under names resvg can match: the cuts that
    bac-design-export makes all carry the variable font's family name."""
    from fontTools.ttLib import TTFont

    chosen = {(f.family, f.weight, f.style): f.path for f in faces(fonts)}
    out = {}
    for slot, (_, weight, style, name) in SLOTS.items():
        source = Path(chosen[("Nunito Sans", weight, style)])
        target = cache_dir() / f"d2-{slot}-{source.stem}.ttf"
        if not target.is_file():
            font = TTFont(source)
            for name_id, value in {
                1: name,
                2: "Regular",
                4: name,
                6: name.replace(" ", ""),
                16: name,
                17: "Regular",
            }.items():
                font["name"].setName(value, name_id, 3, 1, 0x409)
            font["OS/2"].fsSelection = (font["OS/2"].fsSelection & ~0b100001) | 0b1000000  # regular
            font["head"].macStyle = 0
            target.parent.mkdir(parents=True, exist_ok=True)
            font.save(target)
        out[slot] = target
    return out


def _config(theme: str) -> str:
    """One line of D2 that sets the look's colors; a diagram's own d2-config comes later and wins."""
    colors = "; ".join(f'{slot}: "{color}"' for slot, color in PALETTES[theme].items())
    return f"vars: {{ d2-config: {{ theme-overrides: {{ {colors} }} }} }}\n"


def _d2(program: str, args: list[str], source: str, cwd: Path | None) -> subprocess.CompletedProcess:
    return subprocess.run([program, *args], input=source, capture_output=True, text=True, cwd=cwd, timeout=120)


def _error(stderr: str) -> str:
    """D2's message, its line numbers put back to the block's own (one config line goes in front)."""
    lines = [ln.removeprefix("err: ") for ln in stderr.strip().splitlines() if ln.startswith("err:")]
    text = "; ".join(lines) or stderr.strip() or "the diagram did not compile"
    text = re.sub(r"-:(\d+):(\d+)", lambda m: f"line {int(m.group(1)) - 1}:{m.group(2)}", text)
    return text.replace("failed to compile -: ", "")


def boards(source: str, theme: str, fonts: dict[str, Path], cwd: Path | None = None) -> list[str]:
    """The diagram's boards as SVG: the root, then each step in the diagram's order."""
    program = d2_program()
    if not program:
        raise DiagramError(SETUP)
    look = [f"--pad={PAD}", "--no-xml-tag", "--animate-interval=0"]
    look += [f"--font-{slot}={path}" for slot, path in fonts.items()]
    source = _config(theme) + source
    try:
        root = _d2(program, [*look, "--target=", "--stdout-format=svg", "-", "-"], source, cwd)
        if root.returncode:
            raise DiagramError(f"D2: {_error(root.stderr)}")
        out = [root.stdout]
        # D2 names the boards it writes, in order; a name that is a step renders as steps.<name>
        with tempfile.TemporaryDirectory() as tmp:
            every = _d2(program, [*look, "--target=*", "-", str(Path(tmp) / "all.svg")], source, cwd)
        written = re.findall(r" to \S*?all/(\S+)\.svg", every.stderr)
        for name in [w.removeprefix("steps/") for w in written if w != "index" and "/" not in w.removeprefix("steps/")]:
            step = _d2(program, [*look, f"--target=steps.{name}", "--stdout-format=svg", "-", "-"], source, cwd)
            if step.returncode == 0:
                out.append(step.stdout)
    except OSError as exc:
        raise DiagramError(f"D2 did not start ({exc}). {SETUP}") from exc
    return out


def svg_size(svg: str) -> tuple[float, float]:
    size = re.search(r'<svg[^>]*class="[^"]*d2-svg[^"]*"[^>]*\bwidth="([\d.]+)" height="([\d.]+)"', svg)
    if not size:
        raise DiagramError("D2 returned an SVG without a size")
    return float(size.group(1)), float(size.group(2))


def rasterize(svg: str, fonts: dict[str, Path], zoom: float):
    """One board as an image on transparency."""
    import io

    import resvg_py
    from PIL import Image

    svg = re.sub(r'<rect[^>]*class=" fill-N7"[^>]*/>', "", svg, count=1)  # D2's background
    svg = re.sub(r"@font-face\{[^}]*\}", "", svg)  # the embedded subsets; resvg takes the files
    svg = re.sub(
        r"font-family:d2-\d+-font-(\w+)",
        lambda m: f"font-family:'{SLOTS.get(m.group(1), SLOTS['regular'])[3]}'",
        svg,
    )
    png = resvg_py.svg_to_bytes(
        svg_string=svg, zoom=zoom, skip_system_fonts=True, font_files=[str(p) for p in fonts.values()]
    )
    return Image.open(io.BytesIO(bytes(png))).convert("RGBA")


def draw(
    source: str, theme: str, fonts: dict[str, Path], max_width: float, max_height: float, cwd: Path | None = None
) -> list[bytes]:
    """The diagram's boards as PNGs of one size: one scale for all of them, each board at the left of
    the widest and in the middle of the tallest, so what is already there stays put from step to step."""
    import io

    from PIL import Image

    svgs = boards(source, theme, fonts, cwd)
    sizes = [svg_size(svg) for svg in svgs]
    zoom = min(ZOOM, max_width / max(w for w, _ in sizes), max_height / max(h for _, h in sizes))
    images = [rasterize(svg, fonts, zoom) for svg in svgs]
    width, height = max(i.width for i in images), max(i.height for i in images)
    out = []
    for image in images:
        canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        canvas.paste(image, (0, (height - image.height) // 2))
        data = io.BytesIO()
        canvas.save(data, format="PNG", compress_level=6)
        out.append(data.getvalue())
    return out


def has_diagrams(text: str) -> bool:
    return any(kind == "d2" for page in split_pages(text) for kind, _ in page)


def expand(body: str, theme: str, fonts_dir: Path, max_width: float, max_height: float, cwd: Path | None = None) -> str:
    """The body with every d2 block drawn: an image per board, and a page per step."""
    pages = split_pages(body)
    if not any(kind == "d2" for page in pages for kind, _ in page):
        return body
    fonts = diagram_fonts(fonts_dir)
    drawn = []
    for parts in pages:
        page = []
        for kind, value in parts:
            if kind == "d2":
                pngs = draw(value, theme, fonts, max_width, max_height * SHARE, cwd)
                page.append(
                    (
                        "d2",
                        ["![diagram](data:image/png;base64," + base64.b64encode(p).decode("ascii") + ")" for p in pngs],
                    )
                )
            else:
                page.append((kind, value))
        drawn.append(page)
    return "\n\n---\n\n".join("\n\n".join(str(value) for _, value in parts) for parts in step_pages(drawn))

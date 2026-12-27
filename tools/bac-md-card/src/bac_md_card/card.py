# SPDX-License-Identifier: MIT
"""The page: front matter, layout geometry and the HTML WeasyPrint draws.

Everything is in UHD pixels (3840 x 2160), top left origin, the way the overlay
images come out; BAC VSE Tools scales them to the edit.
"""

from __future__ import annotations

import html as htmllib
import re
from dataclasses import dataclass
from importlib.resources import files

from bac_design_export.document import _markdown

W, H = 3840, 2160
MARGIN = 192  # safe margin, the lower thirds' default position
GAP = 96  # between card and window
PAD = 120  # inside the card
LAYOUTS = ("full", "left", "right", "credits", "credits-left", "credits-right")
THEMES = ("dark", "light")
CREDITS_WIDTH = 2400  # the credits column
NAME_GAP = 96  # between names in a row

FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int

    def as_list(self) -> list[int]:
        return [self.x, self.y, self.w, self.h]


def split_front(text: str) -> tuple[dict[str, str], str]:
    """``key: value`` lines between two ``---`` at the very top, and the rest."""
    match = FRONT.match(text.replace("\r\n", "\n"))
    if not match:
        return {}, text
    meta = {}
    for line in match.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip():
            meta[key.strip().lower()] = value.strip()
    return meta, text[match.end() :]


def geometry(layout: str) -> tuple[Rect | None, Rect | None]:
    """The card and the window (for video or stills) of a layout. The credits scroll has neither; the
    half-frame credits have the card of the beside layouts and no window."""
    full_w = W - 2 * MARGIN
    side = round((full_w - GAP) * 0.47)  # the card's share beside a window
    win_w = full_w - GAP - side
    win_h = round(win_w * 9 / 16)
    win_y = (H - win_h) // 2
    if layout == "full":
        return Rect(MARGIN, MARGIN, full_w, H - 2 * MARGIN), None
    if layout == "left":
        return Rect(MARGIN, MARGIN, side, H - 2 * MARGIN), Rect(MARGIN + side + GAP, win_y, win_w, win_h)
    if layout == "right":
        return Rect(MARGIN + win_w + GAP, MARGIN, side, H - 2 * MARGIN), Rect(MARGIN, win_y, win_w, win_h)
    if layout == "credits":
        return None, None
    if layout == "credits-left":
        return geometry("left")[0], None
    if layout == "credits-right":
        return geometry("right")[0], None
    raise ValueError(f"unknown layout {layout!r}")


def body_html(text: str) -> tuple[dict[str, str], str]:
    """Front matter and the rendered body. A ``# Title`` gets the kicker and eyebrow above it;
    a ``---`` line (a thematic break) starts a new page."""
    meta, body = split_front(text)
    markup = _markdown().render(body)
    eyebrow = meta.get("eyebrow", "")
    if eyebrow:
        label = f'<p class="eyebrow"><span class="kicker"></span>{htmllib.escape(eyebrow)}</p>'
        # every h1: a page repeated for a diagram's steps repeats its title
        markup = markup.replace("<h1>", label + "<h1>") if "<h1>" in markup else label + markup
    return meta, markup


def css() -> str:
    return files("bac_md_card").joinpath("card.css").read_text(encoding="utf-8")


def body_class(layout: str) -> str:
    return "credits-half" if layout in ("credits-left", "credits-right") else layout


def motion(layout: str) -> str:
    """How BAC VSE Tools moves the images: Markdown pages cut, half-frame credits rise in and cross-fade
    from page to page, the credits column rises in and scrolls when it is taller than the frame."""
    return {"credits": "credits-scroll", "credits-left": "credits-pages", "credits-right": "credits-pages"}.get(
        layout, "pages"
    )


def page_rules(layout: str, height: int) -> str:
    """@page and the fixed card and window boxes, from the geometry."""
    card, window = geometry(layout)
    if card is None:  # credits: one tall page, a centered column, three names to a row
        side = (W - CREDITS_WIDTH) // 2
        name = (CREDITS_WIDTH - 3 * NAME_GAP) // 3
        return (
            f"@page {{ size: {W}px {height}px; margin: {MARGIN}px {side}px; }}\n.credits li {{ flex: 0 0 {name}px; }}"
        )
    top, left = card.y + PAD, card.x + PAD
    right, bottom = W - card.x - card.w + PAD, H - card.y - card.h + PAD
    rules = [
        f"@page {{ size: {W}px {H}px; margin: {top}px {right}px {bottom}px {left}px; }}",
        # fixed boxes are placed against the page area and repeat on every page
        f".card {{ left: {-PAD}px; top: {-PAD}px; width: {card.w}px; height: {card.h}px; }}",
    ]
    if layout.startswith("credits-"):  # two names to a row
        rules.append(f".credits-half li {{ flex: 0 0 {(card.w - 2 * PAD - NAME_GAP) // 2}px; }}")
    if window:
        rules.append(
            f".window {{ left: {window.x - left}px; top: {window.y - top}px; "
            f"width: {window.w}px; height: {window.h}px; }}"
        )
    return "\n".join(rules)


def page(text: str, layout: str, theme: str, fonts_css: str, tokens_css: str, height: int = H) -> str:
    """The HTML document for WeasyPrint."""
    if layout not in LAYOUTS:
        raise ValueError(f"unknown layout {layout!r}")
    if theme not in THEMES:
        raise ValueError(f"unknown theme {theme!r}")
    meta, markup = body_html(text)
    card, window = geometry(layout)
    boxes = ('<div class="card"></div>' if card else "") + ('<div class="window"></div>' if window else "")
    title = htmllib.escape(meta.get("title", "BAC card"))
    return (
        f'<!doctype html><html lang="en" data-theme="{theme}"><head><meta charset="utf-8"><title>{title}</title>'
        f"<style>{fonts_css}\n{tokens_css}\n{css()}\n{page_rules(layout, height)}</style></head>"
        f'<body class="{body_class(layout)}">{boxes}<main>{markup}</main></body></html>'
    )

# SPDX-License-Identifier: MIT
"""HTML to PDF with WeasyPrint, PDF to PNG with alpha with PDFium, and the card's manifest."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

from . import __version__, diagrams
from .card import CREDITS_WIDTH, MARGIN, PAD, H, W, css, geometry, motion, page, split_front

TOOL = "bac-md-card"
PX_PER_PT = 4 / 3  # CSS pixels are 0.75 pt
MAX_CREDITS = 16  # screens: the tallest credits scroll, 34 560 px


def pdf(markup: str, base: Path) -> bytes:
    from weasyprint import HTML

    return HTML(string=markup, base_url=str(base)).write_pdf()


def page_count(markup: str, base: Path) -> int:
    from weasyprint import HTML

    return len(HTML(string=markup, base_url=str(base)).render().pages)


def rasterize(data: bytes) -> list:
    """Each page as an RGBA PIL image at one pixel per CSS pixel, transparent where nothing is drawn."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(data)
    images = []
    for i in range(len(doc)):
        bitmap = doc[i].render(scale=PX_PER_PT, fill_color=(0, 0, 0, 0), may_draw_forms=False)
        images.append(bitmap.to_pil().convert("RGBA"))
    doc.close()
    return images


def trim_bottom(image, pad: int = MARGIN):
    """Cut the empty rows below the last drawn pixel, keeping ``pad`` of them."""
    box = image.getchannel("A").getbbox()
    bottom = (box[3] if box else 0) + pad
    return image.crop((0, 0, image.width, min(image.height, bottom)))


def source_hash(text: str, layout: str, theme: str) -> str:
    h = hashlib.sha256()
    for part in (text, layout, theme, css(), __version__, f"diagrams {diagrams.ZOOM} {diagrams.SHARE}"):
        h.update(part.encode("utf-8"))
        h.update(b"\0")
    return h.hexdigest()[:16]


def with_diagrams(text: str, layout: str, theme: str, fonts_dir: Path, base: Path | None = None) -> str:
    """The text with its d2 blocks drawn to fit the layout's card (see ``diagrams``); other text as it is."""
    text = text.replace("\r\n", "\n")
    _, body = split_front(text)
    if not diagrams.has_diagrams(body):
        return text
    card, _ = geometry(layout)
    width, height = (card.w - 2 * PAD, card.h - 2 * PAD) if card else (CREDITS_WIDTH, H - 2 * MARGIN)
    return text[: len(text) - len(body)] + diagrams.expand(body, theme, fonts_dir, width, height, base)


def render(text: str, base: Path, layout: str, theme: str, fonts_css: str, tokens_css: str) -> list:
    """The overlay images of one Markdown text. For the half-frame credits the last image is the empty
    card, which BAC VSE Tools shows between pages."""
    if layout in ("credits-left", "credits-right"):
        images = rasterize(pdf(page(text, layout, theme, fonts_css, tokens_css), base))
        return images + rasterize(pdf(page("", layout, theme, fonts_css, tokens_css), base))[:1]
    if layout != "credits":
        return rasterize(pdf(page(text, layout, theme, fonts_css, tokens_css), base))
    # Credits: one page as tall as the content, measured on screen-sized pages first
    screens = page_count(page(text, layout, theme, fonts_css, tokens_css), base)
    if screens > MAX_CREDITS:
        raise ValueError(f"the credits run to {screens} screens; {MAX_CREDITS} is the most")
    tall = page(text, layout, theme, fonts_css, tokens_css, height=(screens + 1) * H)
    return [trim_bottom(rasterize(pdf(tall, base))[0])]


def write(images: list, out: Path, *, source: Path, text: str, layout: str, theme: str) -> dict:
    """PNGs and ``card.json`` into ``out``; earlier pages there are removed first. The half-frame credits'
    last image (from ``render``) is written as ``card.png``."""
    out.mkdir(parents=True, exist_ok=True)
    for old in [*out.glob("page-*.png"), out / "card.png"]:
        old.unlink(missing_ok=True)
    card = None
    if motion(layout) == "credits-pages":
        *images, blank = images
        card = "card.png"
        _png(blank, out / card)
    names = []
    for i, image in enumerate(images, 1):
        name = f"page-{i:02d}.png"
        _png(image, out / name)
        names.append(name)
    _, window = geometry(layout)
    manifest = {
        "tool": f"{TOOL} {__version__}",
        "source": source.name,  # the Markdown beside the .cards folder
        "source_hash": source_hash(text, layout, theme),
        "layout": layout,
        "theme": theme,
        "size": [W, H],
        "pages": names,
        "page_size": [images[0].width, images[0].height] if images else [W, H],
        "window": window.as_list() if window else None,
        "motion": motion(layout),
        "card": card,  # the empty card, shown between pages
    }
    (out / "card.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def _png(image, path: Path) -> None:
    buf = io.BytesIO()
    image.save(buf, format="PNG", optimize=False, compress_level=6)
    path.write_bytes(buf.getvalue())


def output_dir(source: Path, layout: str, theme: str) -> Path:
    """``notes.md`` -> ``notes.cards/full-dark/`` beside it."""
    return source.with_name(f"{source.stem}.cards") / f"{layout}-{theme}"

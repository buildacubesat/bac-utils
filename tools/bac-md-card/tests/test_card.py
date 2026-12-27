# SPDX-License-Identifier: MIT
"""Front matter, geometry and the HTML; one rendering when WeasyPrint and the fonts are there."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from bac_design_export.cli import find_design
from bac_md_card import card, render
from bac_md_card.card import GAP, MARGIN, H, W

from bac_common.testing import assert_standard_flags

DESIGN = find_design(Path(__file__).resolve().parents[3]) or Path("/nonexistent")

TEXT = """---
eyebrow: EPS · v2r2
title: Battery
---
# Battery Contact PCB

Two **18650** cells.

---

## Second Page
"""


def test_front_matter():
    meta, body = card.split_front(TEXT)
    assert meta == {"eyebrow": "EPS · v2r2", "title": "Battery"}
    assert body.startswith("# Battery Contact PCB")
    assert card.split_front("# No front matter\n") == ({}, "# No front matter\n")


def test_eyebrow_goes_above_the_title():
    _, markup = card.body_html(TEXT)
    assert markup.index('class="eyebrow"') < markup.index("<h1>")
    assert '<span class="kicker"></span>EPS · v2r2' in markup
    assert "<hr />" in markup or "<hr>" in markup  # a page break


@pytest.mark.parametrize("layout", ["left", "right"])
def test_card_and_window_share_the_width(layout):
    c, w = card.geometry(layout)
    left, right = (c, w) if layout == "left" else (w, c)
    assert left.x == MARGIN
    assert right.x == left.x + left.w + GAP
    assert right.x + right.w == W - MARGIN
    assert abs(w.w / w.h - 16 / 9) < 0.01
    assert w.y + w.h / 2 == pytest.approx(H / 2, abs=1)


def test_full_and_credits():
    full, window = card.geometry("full")
    assert (full.x, full.y, full.w, full.h, window) == (MARGIN, MARGIN, W - 2 * MARGIN, H - 2 * MARGIN, None)
    assert card.geometry("credits") == (None, None)
    with pytest.raises(ValueError):
        card.geometry("diagonal")


def test_half_frame_credits_use_the_side_card():
    assert card.geometry("credits-left") == (card.geometry("left")[0], None)
    assert card.geometry("credits-right") == (card.geometry("right")[0], None)
    html = card.page(TEXT, "credits-right", "dark", "", "")
    assert 'class="credits-half"' in html and 'class="card"' in html and 'class="window"' not in html
    assert ".credits-half li { flex: 0 0" in html
    assert [card.motion(x) for x in ("full", "credits", "credits-left")] == ["pages", "credits-scroll", "credits-pages"]


def test_page_has_the_theme_and_boxes():
    html = card.page(TEXT, "left", "light", "", "")
    assert 'data-theme="light"' in html
    assert '<div class="card"></div><div class="window"></div>' in html
    assert "@page { size: 3840px 2160px;" in html
    credits = card.page(TEXT, "credits", "dark", "", "", height=9000)
    assert "size: 3840px 9000px" in credits and 'class="card"' not in credits


def test_source_hash_follows_text_layout_and_theme():
    base = render.source_hash(TEXT, "full", "dark")
    assert base == render.source_hash(TEXT, "full", "dark")
    assert (
        len(
            {
                base,
                render.source_hash(TEXT + "x", "full", "dark"),
                render.source_hash(TEXT, "left", "dark"),
                render.source_hash(TEXT, "full", "light"),
            }
        )
        == 4
    )


def test_trim_bottom():
    from PIL import Image

    image = Image.new("RGBA", (40, 400), (0, 0, 0, 0))
    image.paste((255, 255, 255, 255), (0, 10, 40, 50))
    assert render.trim_bottom(image, pad=20).size == (40, 70)


def test_output_dir():
    assert render.output_dir(Path("/v/notes.md"), "left", "dark") == Path("/v/notes.cards/left-dark")


def test_standard_flags():
    from bac_md_card import __version__, cli

    assert_standard_flags(cli._main, "bac-md-card", __version__)


@pytest.mark.skipif(not (DESIGN / "fonts").is_dir(), reason="needs the bac-design checkout next to bac-utils")
def test_renders_pages_with_alpha(tmp_path):
    pytest.importorskip("weasyprint")
    from bac_design_export.fonts import faces, font_face_css
    from bac_design_export.render import tokens_css

    source = tmp_path / "notes.md"
    source.write_text(TEXT, encoding="utf-8")
    styles = (font_face_css(faces(DESIGN / "fonts")), tokens_css())
    images = render.render(TEXT, tmp_path, "left", "dark", *styles)
    assert len(images) == 2 and images[0].size == (W, H)
    corner, inside = images[0].getpixel((5, 5)), images[0].getpixel((MARGIN + 40, MARGIN + 40))
    assert corner[3] == 0 and inside[3] == 255
    manifest = render.write(
        images, render.output_dir(source, "left", "dark"), source=source, text=TEXT, layout="left", theme="dark"
    )
    saved = json.loads((tmp_path / "notes.cards" / "left-dark" / "card.json").read_text())
    assert saved == manifest and saved["pages"] == ["page-01.png", "page-02.png"] and saved["window"]


def test_half_frame_credits_write_the_empty_card(tmp_path):
    pytest.importorskip("weasyprint")
    if not DESIGN.is_dir():
        pytest.skip("needs the bac-design checkout next to bac-utils")
    from bac_design_export.fonts import faces, font_face_css
    from bac_design_export.render import tokens_css

    source = tmp_path / "thanks.md"
    source.write_text("# Thank You\n\n## Ko-fi\n\n- Ada\n- Grace\n", encoding="utf-8")
    styles = (font_face_css(faces(DESIGN / "fonts")), tokens_css())
    text = source.read_text(encoding="utf-8")
    images = render.render(text, tmp_path, "credits-left", "dark", *styles)
    assert len(images) == 2  # one page and the empty card
    out = render.output_dir(source, "credits-left", "dark")
    manifest = render.write(images, out, source=source, text=text, layout="credits-left", theme="dark")
    assert manifest["pages"] == ["page-01.png"] and manifest["card"] == "card.png"
    assert manifest["motion"] == "credits-pages" and (out / "card.png").is_file()
    page, blank = images
    assert page.getchannel("A").getbbox() == blank.getchannel("A").getbbox()  # the same card
    assert page.tobytes() != blank.tobytes()


def test_design_found_from_anywhere(tmp_path, monkeypatch):
    from bac_md_card import cli

    from bac_common.errors import ConfigError

    def checkout(folder):
        (folder / "guides").mkdir(parents=True)
        (folder / "fonts").mkdir()
        return folder

    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    source = downloads / "notes.md"
    monkeypatch.chdir(downloads)
    monkeypatch.delenv("BAC_DESIGN", raising=False)
    monkeypatch.setattr(cli, "DEFAULT_DESIGN", tmp_path / "bac" / "bac-design")
    with pytest.raises(ConfigError):
        cli._design(None, source)
    home = checkout(tmp_path / "bac" / "bac-design")
    assert cli._design(None, source) == home
    elsewhere = checkout(tmp_path / "elsewhere")
    monkeypatch.setenv("BAC_DESIGN", str(elsewhere))
    assert cli._design(None, source) == elsewhere
    beside = checkout(downloads / "bac-design")
    assert cli._design(None, source) == beside.resolve()

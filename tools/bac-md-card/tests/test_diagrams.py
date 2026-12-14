# SPDX-License-Identifier: MIT
"""D2 blocks: finding them, a page per step, and (with the d2 program installed) drawing them."""

import io
from pathlib import Path

import pytest
from bac_design_export.cli import find_design
from bac_md_card import diagrams, render

DESIGN = find_design(Path(__file__).resolve().parents[3]) or Path("/nonexistent")
TEXT = """# Power

Intro.

```d2
a -> b
steps: {
  one: { c }
}
```

After.

---

```python
x = "```d2"
---
```

Title
---
"""


def test_split_pages_finds_d2_blocks_and_page_breaks():
    pages = diagrams.split_pages(TEXT)
    assert [[kind for kind, _ in page] for page in pages] == [["text", "d2", "text"], ["text"]]
    assert pages[0][1][1] == "a -> b\nsteps: {\n  one: { c }\n}"
    # a rule inside another fence and a setext underline are not page breaks
    assert "---\n```" in pages[1][0][1] and pages[1][0][1].rstrip().endswith("Title\n---")
    assert diagrams.has_diagrams(TEXT) and not diagrams.has_diagrams("# Title\n\n```python\nd2\n```\n")


def test_step_pages_repeat_the_page_per_board():
    pages = [[("text", "t"), ("d2", ["a1", "a2", "a3"]), ("d2", ["b1"])], [("text", "end")]]
    out = diagrams.step_pages(pages)
    assert out == [
        [("text", "t"), ("board", "a1"), ("board", "b1")],
        [("text", "t"), ("board", "a2"), ("board", "b1")],
        [("text", "t"), ("board", "a3"), ("board", "b1")],
        [("text", "end")],
    ]


def test_text_without_diagrams_is_left_alone():
    text = "---\neyebrow: EPS\n---\n\n# Title\n\nBody.\n"
    assert render.with_diagrams(text, "full", "dark", DESIGN / "fonts") == text


needs_d2 = pytest.mark.skipif(
    not (diagrams.d2_program() and DESIGN.is_dir()), reason="needs the d2 program and a bac-design checkout"
)


@needs_d2
def test_draws_one_image_per_board_at_one_size():
    from PIL import Image

    fonts = diagrams.diagram_fonts(DESIGN / "fonts")
    pngs = diagrams.draw("a: Cells\nsteps: {\n  one: { b: Battery; a -> b }\n}", "dark", fonts, 3000, 900)
    images = [Image.open(io.BytesIO(p)) for p in pngs]
    assert len(images) == 2 and images[0].size == images[1].size and images[0].mode == "RGBA"
    assert images[0].width <= 3000 and images[0].height <= 900
    first, second = (i.getchannel("A").getbbox() for i in images)
    assert first[0] == second[0] and first[2] < second[2]  # the same left edge, the step adds to the right
    # the labels are drawn (the fonts match): light pixels on the dark shapes
    assert images[0].convert("L").getextrema()[1] > 200


@needs_d2
def test_expand_gives_a_page_per_step_and_reports_bad_d2():
    body = "# T\n\n```d2\na\nsteps: {\n  one: { b }\n  two: { c }\n}\n```\n"
    out = diagrams.expand(body, "light", DESIGN / "fonts", 2000, 1000)
    assert out.count("![diagram](data:image/png;base64,") == 3 and out.count("\n---\n") == 2
    assert out.count("# T") == 3
    with pytest.raises(diagrams.DiagramError, match="D2"):
        diagrams.expand("```d2\na -> {\n```\n", "dark", DESIGN / "fonts", 2000, 1000)


@needs_d2
def test_steps_come_in_the_diagram_order_and_errors_name_the_line():
    fonts = diagrams.diagram_fonts(DESIGN / "fonts")
    svgs = diagrams.boards("a\nsteps: {\n  zeta: { b }\n  alpha: { c }\n}\nlayers: { deep: { x } }", "dark", fonts)
    assert len(svgs) == 3  # the root and the two steps; the layer is not a page
    assert svgs[1].count("<text") == 2 and svgs[2].count("<text") == 3  # zeta before alpha
    assert "#1F1E1D" in svgs[0]  # the look's background slot reached D2
    with pytest.raises(diagrams.DiagramError, match="line 1:"):
        diagrams.boards("a -> {", "dark", fonts)


def test_missing_d2_says_what_to_install(monkeypatch):
    monkeypatch.setattr(diagrams, "d2_program", lambda: None)
    with pytest.raises(diagrams.DiagramError, match="d2 program"):
        diagrams.boards("a", "dark", {})

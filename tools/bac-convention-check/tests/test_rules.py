# SPDX-License-Identifier: MIT
from __future__ import annotations

from pathlib import Path

import pytest
from bac_convention_check.builtins import BUILTINS
from bac_convention_check.engine import FileIndex, enumerate_files, path_matches, run_rules
from bac_convention_check.prose import (
    LEGACY_STATUSES,
    STATUS_LABELS,
    relative_targets,
    speller,
    status_problem,
    title_case,
)
from bac_convention_check.rules import Rule, apply_options, load_rule_set, load_rules

from bac_common.errors import ConfigError


def scan(root: Path, sets=("guide",), **kwargs):
    files, _ = enumerate_files(root)
    index = FileIndex(root, files)
    results = run_rules(load_rules(list(sets)), index, builtins=BUILTINS, **kwargs)
    return {r.rule.id: r for r in results}


# Rule id → (expected hit count, substring expected in one hit) for the dirty tree.
EXPECTED = {
    "A1": (1, "em dash"),
    "A2": (1, "100x100"),
    "A3": (1, "🚀"),
    "A4": (1, "curly"),
    "A5": (1, "quoted"),
    "A6": (1, "Straße"),
    "A7": (1, "12,059 CHF"),
    "B1": (1, "Bac project"),
    "B2": (1, "buildacubesat says"),
    "B3": (1, "Bac-notes.txt"),
    "F1": (1, "Internal Tools Design Language"),
    "H1": (1, "API_KEY"),
    "H2": (1, "config-v1.2.yml"),
    "L1": (1, "src/demo/cli.py"),
    "L2": (1, "no-license/pyproject.toml"),
    "L3": (1, "table form"),
    "P1": (1, ">=3.10"),
    "P2": (2, "setuptools"),
    "P3": (2, "rich<14"),
    "P4": (1, "demo-tool"),
    "P5": (2, "demo.main:run"),
    "V1": (1, "src/demo/cli.py"),
    "V2": (1, "config-v1.2.yml"),
    "R1": (1, "README.md"),
    "R2": (1, "README.md"),
    "U1": (1, "bac-hardware"),
    "S1": (1, "SPI master"),
    "S2": (2, "centre → center"),
    "T1": (1, "Getting Started With the Boards"),
    "T2": (1, "available is not a status label"),
}


def test_every_guide_rule_fires_once_on_the_dirty_tree(dirty):
    results = scan(dirty)
    assert set(results) == {*EXPECTED, "U2"}, "rule set changed; update EXPECTED"
    assert results["U2"].count == 0  # checks nothing until a project names its paths
    for rule_id, (count, needle) in EXPECTED.items():
        r = results[rule_id]
        assert r.error is None, (rule_id, r.error)
        assert r.count == count, (rule_id, [f"{h.path}:{h.line}:{h.text}" for h in r.hits])
        assert any(needle in f"{h.path}:{h.text}" for h in r.hits), (rule_id, needle, r.hits)


def test_clean_tree_is_clean(clean):
    results = scan(clean)
    noisy = {k: [f"{h.path}:{h.line}:{h.text}" for h in v.hits] for k, v in results.items() if v.count or v.error}
    assert noisy == {}


def test_binary_files_are_skipped(clean):
    results = scan(clean)
    assert results["A1"].count == 0  # image.bin contains an em dash after a NUL byte


def test_config_excludes_per_rule_and_global(dirty):
    results = scan(dirty, excludes={"A1": ["README.md"]})
    assert results["A1"].count == 0 and results["A4"].count == 1
    results = scan(dirty, excludes={"*": ["README.md", "**/pyproject.toml", "src/**"]})
    assert results["A1"].count == 0 and results["L2"].count == 0 and results["H1"].count == 0


def test_inline_allow_marker(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    (root / "a.md").write_text(
        "one — em dash\ntwo — em dash  <!-- convention-check: allow A1 -->\n"
        "three — ‘x’ <!-- convention-check: allow all -->\nfour — <!-- convention-check: allow B1, A1 -->\n"
    )
    results = scan(root)
    assert results["A1"].count == 1
    assert results["A4"].count == 0


def test_a2_reads_prose_not_link_targets_file_names_or_code(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    (root / "a.md").write_text(
        "- **Panelization**: Yes, 25 boards per panel (5 × 5), with the "
        "[KiKit configuration](../../interconnect-panel-5x5-kikit-v1.8-conf.json) for the panel\n"
        "- [interconnect-panel-4x4-kikit-v1.7-conf.json](interconnect-panel-4x4-kikit-v1.7-conf.json)\n"
        "Run `kikit panelize -p panel-5x5.json`; footprint `LQFP-64_10x10mm`.\n"
        "[preset]: ../panel-5x5.json\n"
        "See <https://example.org/5x5> or https://example.org/4x4.\n"
        "A 100x100 mm board, see [the 2x2 panel](a.md).\n"
        "``a ` b`` then a 5x5 grid and `c`\n"
        "[^1]: 100x100 mm is the standard size.\n"
        'An <img src="render-5x5.webp"> and HTTPS://EXAMPLE.ORG/5x5.\n'
        "An <a href='grid-5x5.html'>archive</a> with <img src='render-5x5.webp'>.\n"
        "The header [2x2.5] and the [2x2.5mm](header.md) one.\n"
        "Print [cradle-5x5.3mf](cradle-5x5.3mf) or [panel-5x5.STEP].\n"
        "It's a 5x5 grid, isn't it?\n"
    )
    hits = scan(root)["A2"].hits
    # prose is still read, beside code spans, in footnotes, in brackets and between apostrophes
    assert [h.line for h in hits] == [6, 7, 8, 11, 13]
    assert hits[0].text == "A 100x100 mm board, see [the 2x2 panel](a.md)."  # the finding shows the line as written


def test_a_mask_blanks_spans_before_the_pattern(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    (root / "a.md").write_text("keep X here\n`X` only in code\n")
    rule = Rule(id="Z1", title="t", severity="blocking", kind="regex", pattern="X", mask="`[^`]*`")
    results = run_rules([rule], FileIndex(root, ["a.md"]))
    assert [h.line for h in results[0].hits] == [1]
    bad = tmp_path / "bad.toml"
    bad.write_text(
        '[[rules]]\nid = "X1"\ntitle = "t"\nseverity = "blocking"\nkind = "regex"\npattern = "x"\nmask = "("\n'
    )
    with pytest.raises(ConfigError, match="invalid mask regex"):
        load_rule_set(bad)


def test_counts_are_full_even_when_output_is_truncated(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    (root / "a.md").write_text("\n".join(f"line {i} — dash" for i in range(50)) + "\n")
    results = scan(root)
    assert results["A1"].count == 50


def test_git_enumeration_honours_gitignore_and_includes_untracked(git_repo):
    files, source = enumerate_files(git_repo)
    assert source == "git ls-files"
    assert "untracked.md" in files and "ignored/x.md" not in files
    files, source = enumerate_files(git_repo, use_git=False)
    assert source == "directory walk"
    assert "ignored/x.md" in files


def test_path_matching():
    assert path_matches("a/b/c.py", "*.py")
    assert path_matches("a/b/cli.py", "**/cli.py")
    assert path_matches("cli.py", "**/cli.py")
    assert path_matches(".github/workflows/ci.yml", ".github/**")
    assert path_matches("x/zephyr/y.yml", "**/zephyr/**")
    assert not path_matches("a/b/c.py", "*.md")
    assert not path_matches("src/README.md", "README.md") or path_matches("src/README.md", "**/README.md")
    assert path_matches("Kconfig.board", "Kconfig*")


def test_rule_set_validation(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text('[[rules]]\nid = "X1"\ntitle = "t"\nseverity = "blocking"\nkind = "regex"\npattern = "(unclosed"\n')
    with pytest.raises(ConfigError, match="invalid pattern regex"):
        load_rule_set(bad)
    bad.write_text('[[rules]]\nid = "X1"\ntitle = "t"\nseverity = "maybe"\nkind = "regex"\npattern = "x"\n')
    with pytest.raises(ConfigError, match="severity"):
        load_rule_set(bad)
    bad.write_text('[[rules]]\nid = "A1"\ntitle = "t"\nseverity = "blocking"\nkind = "regex"\npattern = "x"\n')
    with pytest.raises(ConfigError, match="defined in both"):
        load_rules(["guide", str(bad)])
    with pytest.raises(ConfigError, match="Rule set not found"):
        load_rules(["nope"])


def test_unknown_builtin_is_a_rule_error_not_a_crash(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    (root / "a.md").write_text("x\n")
    rule = Rule(id="Z1", title="t", severity="blocking", kind="builtin", builtin="does_not_exist")
    results = run_rules([rule], FileIndex(root, ["a.md"]))
    assert results[0].error and "unknown builtin" in results[0].error


def test_firmware_rules_load_and_analyse(tmp_path):
    root = tmp_path / "fw"
    (root / "docs").mkdir(parents=True)
    (root / "src").mkdir()
    (root / "docs" / "tn.md").write_text("Uses the ADS1113 and the TCAN1042 plus TJA1051 and BNO086.\n")
    (root / "src" / "main.c").write_text(
        "#define BAC_NODE 1\n#define ROCI_ADDR 31\nstatic char buf[64];\nU8 aliveNodes;\n"
        "gpio_pin_set(dev, 1, 1);\ncsp_send(conn, p);\nti,ads1113@48\n"
    )
    (root / "app.overlay").write_text("ti,ads1113@48 { };\n")
    results = scan(root, sets=("firmware",))
    assert results["E1"].count == 1 and results["E2"].count == 2
    assert results["E8"].count == 1 and "more than one family" in " ".join(results["E8"].notes)
    assert results["D2"].count == 1 and results["G1"].count == 1 and results["G2"].count == 1
    assert results["G3"].count == 1
    assert results["C1"].count == 1 and "both prefixes" in " ".join(results["C1"].notes)
    orphan_parts = [h.text.split(":")[0] for h in results["E9"].hits]
    assert orphan_parts == ["BNO086", "TCAN1042"]  # ADS1113 is in the overlay; TJA1051 is not a tracked family


# --- S2, T1, T2: the prose rules -------------------------------------------------------------


@pytest.mark.parametrize(
    ("british", "american"),
    [
        ("colour", "color"),
        ("centred", "centered"),
        ("recentring", "recentering"),
        ("greyscale", "grayscale"),
        ("kilometres", "kilometers"),
        ("normalised", "normalized"),
        ("organisation", "organization"),
        ("reinitialise", "reinitialize"),
        ("serialisable", "serializable"),
        ("colourise", "colorize"),
        ("unlabelled", "unlabeled"),
        ("cancelled", "canceled"),
        ("licence", "license"),
        ("analyse", "analyze"),
        ("aluminium", "aluminum"),
    ],
)
def test_speller_respells_british_words(british, american):
    assert speller().american(british) == american


@pytest.mark.parametrize(
    "word",
    ["raise", "otherwise", "precise", "noise", "promise", "exercise", "clockwise", "expertise", "analyses",
     "cancellation", "color", "center", "parameters", "literal", "programmed"],
)  # fmt: skip
def test_speller_leaves_american_words_alone(word):
    assert speller().american(word) is None


def test_speller_reads_identifiers_and_keeps_case():
    found = speller().findings("centre_hz = backgroundColour or GREY  # assertRaises, grey50", frozenset({"grey50"}))
    assert found == [("centre", "center"), ("Colour", "Color"), ("GREY", "GRAY")]


def test_speller_allow_list_is_exact_for_names_with_a_capital():
    allow = frozenset({"CANCELLED", "CancelledError", "mitre_limit"})
    text = 'return {"CANCELLED"}  # cancelled; except asyncio.CancelledError; buffer(MITRE_LIMIT=2, mitre=1)'
    assert speller().findings(text, allow) == [("cancelled", "canceled"), ("mitre", "miter")]


@pytest.mark.parametrize(
    ("heading", "fixed"),
    [
        ("Version history", "Version History"),
        ("3.2 the plan for a tool", "3.2 The Plan for a Tool"),
        ("Day In The Life", "Day In the Life"),
        ("Quick reference – the non-negotiables", "Quick Reference – The Non-negotiables"),
        ("Rules: a summary", "Rules: A Summary"),
        ("What it is for", "What It Is For"),
        ("Installing from source", "Installing From Source"),
        ("`bac-page` commands", "`bac-page` Commands"),
        ("[Getting started](docs/start.md) with marimo", "[Getting Started](docs/start.md) With marimo"),
        ("Shell Scripts (not covered – apply the spirit)", "Shell Scripts (Not Covered – Apply the Spirit)"),
        ("`charger-wqfn16` – 1 to 2 cell Li-ion charger", "`charger-wqfn16` – 1 to 2 Cell Li-ion Charger"),
        ("Simulation report – {{ name }}", "Simulation Report – {{ name }}"),
        (
            "{{ 2200.label }} ({{ 2200.ref_case }}, arms {{ 2200.arm }})",
            "{{ 2200.label }} ({{ 2200.ref_case }}, Arms {{ 2200.arm }})",
        ),
    ],
)
def test_title_case_corrects(heading, fixed):
    assert title_case(heading, allow=frozenset({"marimo"})) == fixed


@pytest.mark.parametrize(
    "heading",
    [
        "What This Is, in One Paragraph",
        "Uses Allowed Without Prior Permission",
        "Brand & Status (Constant Across Light/Dark)",
        "`--init` and `--dry-run`",
        "Orbit Altitude (km)",
        "Download Report (.md)",
        "bac-convention-check v0.3.0",
        "pyproject.toml and README.md",
        "v0.2.3 – 2026-11-01",
        "Setting Up the Toolchain",
        "Log In to Codeberg",
        "Offset in x and y",
        "Class A Amplifier",
        "I2C and SPI on the bacBus With openEMS",
        "{{ name }}",
        "bac ICs Catalog Showcase – Report",
        "Passive Packages Without a bac Footprint (10)",
        "Q&A",
    ],
)
def test_title_case_leaves_alone(heading):
    assert title_case(heading, allow=frozenset({"km"})) == heading


def test_status_values():
    labels, legacy = frozenset(STATUS_LABELS), frozenset(LEGACY_STATUSES)

    def problem(value, strict=False):
        return status_problem(value, labels, legacy, strict=strict)

    assert problem("`RELEASED`") is None and problem("`DO NOT USE`") is None
    assert problem("`TESTING` – samples ordered", strict=True) is None
    assert "`RELEASED`" in problem("Released") and "`DO NOT USE`" in problem("do not use")
    assert problem("`WIP`") == "`WIP` is not a status label"
    assert problem("available (v0.2)") == "available is not a status label"
    assert problem("first article built") is None
    assert problem("first article built", strict=True) == "no status label"
    assert problem("–", strict=True) is None


def test_status_column_is_strict_once_it_uses_a_label(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    (root / "a.md").write_text(
        "| Board | Status |\n| :-- | :-- |\n| EPS | `RELEASED` |\n| OBC | planned |\n| RF | `BETA` |\n\n"
        "| **Status** | Testing |\n| :-- | :-- |\n\n"
        "| Field | Value |\n| :-- | :-- |\n| **Status** | released |\n\n- **Status:** stable\n"
    )
    hits = [h.text for h in scan(root)["T2"].hits]
    assert len(hits) == 4, hits
    assert hits[0].startswith("no status label: | OBC")
    assert hits[1].startswith("`BETA` is not a status label")
    assert hits[2].startswith("released → `RELEASED`")
    assert hits[3].startswith("stable is not a status label")


def test_prose_rules_skip_fences_front_matter_and_marked_lines(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    (root / "a.md").write_text(
        "---\n# not a heading\n---\n# Title\n\n~~~\n## not a heading either\n~~~\n\n"
        "## the colour table <!-- convention-check: allow T1, S2 -->\n\n<!--\n## commented out\n-->\n"
    )
    results = scan(root)
    assert results["T1"].count == 0 and results["S2"].count == 0


def test_options_from_the_project_add_to_the_rule(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    (root / "a.md").write_text("# Notes on grey50\n\n## Wiring the candlelight Adapter\n")
    rules = load_rules(["guide"])
    index = FileIndex(root, ["a.md"])
    before = {r.rule.id: r for r in run_rules(rules, index, builtins=BUILTINS)}
    assert before["S2"].count == 1 and before["T1"].count == 1
    apply_options(rules, {"S2": {"allow": ["grey50"]}, "T1": {"allow": ["candlelight"]}, "ZZ": {"x": 1}})
    after = {r.rule.id: r for r in run_rules(rules, index, builtins=BUILTINS)}
    assert after["S2"].count == 0 and after["T1"].count == 0
    t1 = next(r for r in rules if r.id == "T1")
    assert t1.options["allow"] == ["candlelight"]  # added to the built-in units and command names
    (root / "b.md").write_text("# Thickness in mm With uv\n")
    assert (
        next(r for r in run_rules(rules, FileIndex(root, ["b.md"]), builtins=BUILTINS) if r.rule.id == "T1").count == 0
    )


# --- U2: relative links ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "targets"),
    [
        ("See [the README](../README.md) and [the site](https://example.org/a).", ["../README.md"]),
        ("[![Top](top.webp)](<../docs/top view.md>)", ["top.webp", "../docs/top view.md"]),
        ('[`v2r1.md`](v2r1.md#changes "Older")', ["v2r1.md#changes"]),
        ("[root](/docs) and [no scheme](codeberg.org/x)", ["/docs", "codeberg.org/x"]),
        ("[bom]: ../bom.csv", ["../bom.csv"]),
        ("<a href='../a.md'>a</a> <img src=\"b.png\">", ["../a.md", "b.png"]),
        ("[limits](#known-limitations), [mail](mailto:a@example.org), <https://example.org>", []),
        ("[^1]: a footnote", []),
        ("Write `[a](b.md)` or ``[`a`](b.md)`` <!-- [a](b.md) -->", []),
        ("A list [a] (b.md) and [ ] a box", []),
    ],
)
def test_relative_targets(line, targets):
    assert relative_targets(line) == targets


@pytest.mark.parametrize("paths", [["**/releases/*.md"], "**/releases/*.md"])
def test_relative_links_only_in_the_paths_a_project_names(tmp_path, paths):
    root = tmp_path / "r"
    note = (
        "[bom](../bom.csv)\n[pcb](https://example.org/pcb)\n```\n[a](b.md)\n```\n"
        "[old](v1r1.md) <!-- convention-check: allow U2 -->\n"
    )
    (root / "board" / "releases").mkdir(parents=True)
    (root / "board" / "releases" / "v1r2.md").write_text(note)
    (root / "board" / "README.md").write_text(note)
    rules = load_rules(["guide"])
    apply_options(rules, {"U2": {"paths": paths}})
    files, _ = enumerate_files(root)
    u2 = next(r for r in run_rules(rules, FileIndex(root, files), builtins=BUILTINS) if r.rule.id == "U2")
    assert [(h.path, h.line) for h in u2.hits] == [("board/releases/v1r2.md", 1)]
    assert u2.hits[0].text == "../bom.csv: [bom](../bom.csv)"


def test_rule_options_must_be_a_table(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text(
        '[[rules]]\nid = "X1"\ntitle = "t"\nseverity = "advisory"\nkind = "builtin"\n'
        'builtin = "heading_case"\noptions = ["mm"]\n'
    )
    with pytest.raises(ConfigError, match="options must be a table"):
        load_rule_set(bad)

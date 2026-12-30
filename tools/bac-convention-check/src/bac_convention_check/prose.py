# SPDX-License-Identifier: MIT
"""Prose conventions of the Project & Tooling Guide, Sections 2.11 and 6, and links.

Four analyses, registered in :data:`bac_convention_check.builtins.BUILTINS`:

``british_spelling``
    Words from ``data/spelling.toml`` in prose, comments, strings and
    identifiers. Identifiers are split at underscores, digits and camelCase
    humps, so a British word inside a longer name is found.
``heading_case``
    Markdown headings that are not Title Case. The rule itself is
    :func:`bac_common.titlecase.title_case`; it returns the corrected heading,
    which the finding prints.
``status_labels``
    Status cells and ``**Status**:`` lines in Markdown that carry something
    other than one of the uppercase inline-code labels.
``relative_links``
    Links and images without a full URL, in the files the rule's ``paths``
    option names.

Markdown is read line by line: fenced blocks, YAML front matter and HTML
comments are skipped where a rule says so; inline code spans and link
targets are never judged, because they quote something verbatim.
"""

from __future__ import annotations

import re
import tomllib
from collections import Counter
from collections.abc import Iterator
from functools import cache
from importlib import resources

from bac_common.titlecase import FLEXIBLE_WORDS, LOWERCASE_TERMS, SMALL_WORDS, title_case

from .engine import FileIndex, Hit, _allowed, any_match
from .rules import Rule

CLIP = 160

_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_URL_RE = re.compile(r"(?:https?://|www\.)\S+")
_CODE_SPAN_RE = re.compile(r"`[^`]*`")
_LINK_TARGET_RE = re.compile(r"\]\([^)]*\)")


def _clip(text: str) -> str:
    text = text.strip()
    return text if len(text) <= CLIP else text[: CLIP - 1] + "…"


def _option_list(rule: Rule, key: str) -> list[str]:
    value = rule.options.get(key, [])
    return [str(v) for v in value] if isinstance(value, list) else []


def markdown_lines(lines: list[str]) -> Iterator[tuple[int, str]]:
    """Lines of a Markdown file outside fenced blocks, YAML front matter and HTML comments."""
    fence: str | None = None
    in_comment = False
    in_front_matter = bool(lines) and lines[0].strip() == "---"
    for no, line in enumerate(lines, start=1):
        if in_front_matter:
            if no > 1 and line.strip() in ("---", "..."):
                in_front_matter = False
            continue
        m = _FENCE_RE.match(line)
        if fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line.strip().strip("`~"):
                fence = None
            continue
        if m:
            fence = m.group(1)
            continue
        if in_comment:
            in_comment = "-->" not in line
            continue
        if line.lstrip().startswith("<!--") and "-->" not in line:
            in_comment = True
            continue
        yield no, line


# ---------------------------------------------------------------------------
# S2 – British spellings
# ---------------------------------------------------------------------------

_ISE_ENDINGS = ("e", "es", "ed", "ing", "ation", "ations", "er", "ers", "able")
_WORD_RE = re.compile(r"[A-Za-z]+")
_HUMP_RE = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
_IDENT_RE = re.compile(r"[A-Za-z0-9_]+")


class Speller:
    """British → American lookup built from the bundled word data."""

    def __init__(self, data: dict):
        self.stems: dict[str, str] = dict(data.get("stems", {}))
        self.words: dict[str, str] = dict(data.get("words", {}))
        self.prefixes: tuple[str, ...] = tuple(data.get("prefixes", {}).get("list", []))
        ise = sorted(data.get("ise", {}).get("stems", []), key=len, reverse=True)
        prefix = "|".join(self.prefixes)
        self._ise_re = re.compile(rf"^((?:{prefix})?(?:{'|'.join(ise)}))is({'|'.join(_ISE_ENDINGS)})$")
        self._stem_re = re.compile("|".join(sorted(self.stems, key=len, reverse=True)))
        triggers = [*self.stems, *self.words, *(f"{s}is" for s in ise)]
        self._quick_re = re.compile("|".join(sorted(triggers, key=len, reverse=True)), re.IGNORECASE)

    def maybe(self, line: str) -> bool:
        """Cheap pre-filter: can this line hold a listed word at all?"""
        return bool(self._quick_re.search(line))

    def american(self, word: str) -> str | None:
        """The American spelling of one lowercase word, or None when it is not listed."""
        fixed = self.words.get(word)
        if fixed is None:
            for prefix in self.prefixes:
                rest = self.words.get(word[len(prefix) :]) if word.startswith(prefix) else None
                if rest is not None:
                    fixed = prefix + rest
                    break
        if fixed is None:
            fixed = self._stem_re.sub(lambda m: self.stems[m.group(0)], word)
            m = self._ise_re.match(fixed)
            if m:
                fixed = f"{m.group(1)}iz{m.group(2)}"
        return fixed if fixed != word else None

    def findings(self, text: str, allow: frozenset[str] = frozenset()) -> list[tuple[str, str]]:
        """``(british, american)`` pairs in ``text``, in order, case kept, duplicates dropped.

        ``allow`` holds names that keep their spelling. An entry with a capital
        in it matches as written (``CANCELLED``, ``CancelledError``); a
        lowercase entry matches in any case. Either may be a whole identifier
        (``grey50``), a word or one hump of a camelCase name.
        """

        def allowed(name: str) -> bool:
            return name in allow or name.lower() in allow

        out: list[tuple[str, str]] = []
        for ident in _IDENT_RE.finditer(text):
            if allowed(ident.group(0)):
                continue
            for word in _WORD_RE.finditer(ident.group(0)):
                if allowed(word.group(0)):
                    continue
                for part in _HUMP_RE.findall(word.group(0)):
                    fixed = None if allowed(part) else self.american(part.lower())
                    if fixed is not None and (part, _like(part, fixed)) not in out:
                        out.append((part, _like(part, fixed)))
        return out


def _like(sample: str, word: str) -> str:
    """``word`` in the casing of ``sample`` (lower, Capitalized or UPPER)."""
    if sample.isupper() and len(sample) > 1:
        return word.upper()
    return word[:1].upper() + word[1:] if sample[:1].isupper() else word


@cache
def speller() -> Speller:
    path = resources.files("bac_convention_check").joinpath("data", "spelling.toml")
    return Speller(tomllib.loads(path.read_text(encoding="utf-8")))


def british_spelling(rule: Rule, index: FileIndex, files: list[str]) -> tuple[list[Hit], list[str]]:
    sp = speller()
    allow = frozenset(_option_list(rule, "allow"))
    hits: list[Hit] = []
    seen: Counter[str] = Counter()
    for rel in files:
        lines = index.lines(rel)
        if lines is None:
            continue
        markdown = rel.lower().endswith(".md")
        for no, line in enumerate(lines, start=1):
            if not sp.maybe(line) or _allowed(line, rule.id):
                continue
            text = _URL_RE.sub(" ", line)
            if markdown:
                text = _LINK_TARGET_RE.sub("]", _CODE_SPAN_RE.sub(" ", text))
            pairs = sp.findings(text, allow)
            if not pairs:
                continue
            seen.update(british.lower() for british, _ in pairs)
            hits.append(Hit(rel, no, _clip(", ".join(f"{b} → {a}" for b, a in pairs) + ": " + line.strip())))
    notes = []
    if seen:
        notes.append("most frequent: " + ", ".join(f"{word} ({n})" for word, n in seen.most_common(8)))
    return hits, notes


# ---------------------------------------------------------------------------
# T1 – Title Case headings
# ---------------------------------------------------------------------------

_HEADING_RE = re.compile(r"^( {0,3}#{1,6}[ \t]+)(.*?)([ \t]+#+)?[ \t]*$")


def heading_case(rule: Rule, index: FileIndex, files: list[str]) -> tuple[list[Hit], list[str]]:
    options = {
        "small": frozenset(w.lower() for w in _option_list(rule, "small")) or frozenset(SMALL_WORDS),
        "flexible": frozenset(w.lower() for w in _option_list(rule, "flexible")) or frozenset(FLEXIBLE_WORDS),
        "allow": frozenset(LOWERCASE_TERMS) | frozenset(w.lower() for w in _option_list(rule, "allow")),
    }
    hits: list[Hit] = []
    for rel in files:
        lines = index.lines(rel)
        if lines is None:
            continue
        for no, line in markdown_lines(lines):
            m = _HEADING_RE.match(line)
            if not m or _allowed(line, rule.id):
                continue
            heading = m.group(2)
            fixed = title_case(heading, **options)
            if fixed != heading:
                hits.append(Hit(rel, no, _clip(f"{heading}  →  {fixed}")))
    return hits, []


# ---------------------------------------------------------------------------
# T2 – status labels
# ---------------------------------------------------------------------------

STATUS_LABELS = ("DEVELOPMENT", "TESTING", "RELEASED", "DEPRECATED", "DO NOT USE", "ARCHIVED", "EXTERNAL")
LEGACY_STATUSES = (
    "alpha", "available", "beta", "discontinued", "eol", "experimental", "obsolete", "prototype",
    "retired", "stable", "unreleased", "wip", "work in progress",
)  # fmt: skip

_SEPARATOR_ROW_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
_CELL_SPLIT_RE = re.compile(r"(?<!\\)\|")
_STATUS_LINE_RE = re.compile(r"^\s*(?:[-*+]\s+|>\s*)*(?:\*\*Status\*\*\s*:|\*\*Status:\*\*)\s*(.+)$")
_UPPER_LABEL_RE = re.compile(r"[A-Z][A-Z ]*[A-Z]")
_EMPTY_CELLS = frozenset({"", "-", "–", "n/a", "tbd"})


def _cells(line: str) -> list[str]:
    row = line.strip()
    row = row[1:] if row.startswith("|") else row
    row = row[:-1] if row.endswith("|") and not row.endswith("\\|") else row
    return [c.strip() for c in _CELL_SPLIT_RE.split(row)]


def _plain(cell: str) -> str:
    return re.sub(r"<[^>]+>", " ", cell).replace("*", "").replace("`", "").strip()


def _status_head(value: str) -> str:
    """The leading phrase of a status value: ``available (v0.2)`` → ``available``."""
    return re.split(r"\s[(–-]|[,;:]", _plain(value), maxsplit=1)[0].strip().rstrip(".")


def _names_a_label(value: str, labels: frozenset[str]) -> bool:
    spans = {s.strip() for s in re.findall(r"`([^`]+)`", value)}
    return bool(spans & labels) or _status_head(value).upper() in labels


def status_problem(value: str, labels: frozenset[str], legacy: frozenset[str], *, strict: bool) -> str | None:
    """What is wrong with one status value, or None.

    ``strict`` is for a column that uses the labels: there every cell needs
    one. Elsewhere free text passes; a label in the wrong form or a legacy
    word does not.
    """
    if _plain(value).lower() in _EMPTY_CELLS:
        return None
    spans = [s.strip() for s in re.findall(r"`([^`]+)`", value)]
    upper = [s for s in spans if _UPPER_LABEL_RE.fullmatch(s)]
    unknown = [s for s in upper if s not in labels]
    if unknown:
        return f"`{unknown[0]}` is not a status label"
    if upper:
        return None
    head = _status_head(value)
    if head.upper() in labels:
        return f"{head} → `{head.upper()}` (uppercase, inline code)"
    if head.lower() in legacy:
        return f"{head} is not a status label"
    return "no status label" if strict else None


def status_labels(rule: Rule, index: FileIndex, files: list[str]) -> tuple[list[Hit], list[str]]:
    labels = frozenset(_option_list(rule, "labels")) or frozenset(STATUS_LABELS)
    legacy = frozenset(w.lower() for w in _option_list(rule, "legacy")) or frozenset(LEGACY_STATUSES)
    hits: list[Hit] = []

    def report(rel: str, no: int, line: str, problem: str | None) -> None:
        if problem and not _allowed(line, rule.id):
            hits.append(Hit(rel, no, _clip(f"{problem}: {line.strip()}")))

    for rel in files:
        lines = index.lines(rel)
        if lines is None:
            continue
        rows = list(markdown_lines(lines))
        i = 0
        while i < len(rows):
            no, line = rows[i]
            m = _STATUS_LINE_RE.match(line)
            if m:
                report(rel, no, line, status_problem(m.group(1), labels, legacy, strict=False))
            is_header = "|" in line and i + 1 < len(rows) and rows[i + 1][0] == no + 1
            if not (is_header and _SEPARATOR_ROW_RE.match(rows[i + 1][1])):
                i += 1
                continue
            columns = [n for n, cell in enumerate(_cells(line)) if _plain(cell).lower() == "status"]
            body: list[tuple[int, str, list[str]]] = []
            j = i + 2
            while j < len(rows) and "|" in rows[j][1] and rows[j][0] == rows[j - 1][0] + 1:
                body.append((rows[j][0], rows[j][1], _cells(rows[j][1])))
                j += 1
            for column in columns:
                values = [(n, raw, cells[column]) for n, raw, cells in body if column < len(cells)]
                strict = any(_names_a_label(value, labels) for _, _, value in values)
                for n, raw, value in values:
                    report(rel, n, raw, status_problem(value, labels, legacy, strict=strict))
            if not columns:
                for n, raw, cells in body:  # key-value tables: | **Status** | `TESTING` |
                    if len(cells) > 1 and _plain(cells[0]).lower() == "status":
                        report(rel, n, raw, status_problem(cells[1], labels, legacy, strict=False))
            i = j
    notes = [f"labels: {', '.join(sorted(labels))}"] if hits else []
    return hits, notes


# ---------------------------------------------------------------------------
# U2 – relative links
# ---------------------------------------------------------------------------

_VERBATIM_RE = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)|<!--.*?-->")
_TARGET_RE = re.compile(
    r"\]\(\s*(<[^>]*>|[^)\s]+)"  # [text](target), ![alt](target)
    r"|^ {0,3}\[[^\]^][^\]]*\]:\s*(<[^>]*>|\S+)"  # [label]: target, not a footnote
    r"|\b(?:href|src)\s*=\s*(\"[^\"]*\"|'[^']*')",
    re.IGNORECASE,
)
_FULL_TARGET_RE = re.compile(r"[a-z][a-z0-9+.-]*:|#", re.IGNORECASE)  # a scheme, or a heading of the same text


def relative_targets(line: str) -> list[str]:
    """Link and image targets of one Markdown line that are not a full URL."""
    found = _TARGET_RE.findall(_VERBATIM_RE.sub(" ", line))
    targets = ["".join(groups).strip("<>\"' ") for groups in found]
    return [t for t in targets if t and not _FULL_TARGET_RE.match(t)]


def relative_links(rule: Rule, index: FileIndex, files: list[str]) -> tuple[list[Hit], list[str]]:
    value = rule.options.get("paths", [])
    paths = [value] if isinstance(value, str) else _option_list(rule, "paths")
    hits: list[Hit] = []
    for rel in files:
        lines = index.lines(rel) if any_match(rel, paths) else None
        if lines is None:
            continue
        for no, line in markdown_lines(lines):
            targets = relative_targets(line)
            if targets and not _allowed(line, rule.id):
                hits.append(Hit(rel, no, _clip(f"{', '.join(targets)}: {line.strip()}")))
    return hits, []

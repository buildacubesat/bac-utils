# SPDX-License-Identifier: MIT
"""Title Case as the Project & Tooling Guide, Section 6, defines it.

:func:`title_case` is the rule itself. bac-convention-check judges Markdown
headings with it (rule T1), and tools that write headings from data – the
catalog README, a generated report – set them with it, so what a tool writes
passes the check.
"""

from __future__ import annotations

import re

_HEADING_TOKEN_RE = re.compile(r"`[^`]*`|\{\{.*?\}\}|\]\([^)]*\)|<[^>\s][^>]*>|\s+|(?:(?!\{\{)[^\s`<\]])+|.")
_NUMBERING_RE = re.compile(r"^(?:\d+(?:\.\d+)*\.?|[A-Z]\.\d+(?:\.\d+)*\.?)$")
_NOT_A_WORD_RE = re.compile(r"[\d_/\\@=+.~^#$%|]")
_EDGE_RE = re.compile(r"^([^A-Za-z0-9&§µ]*)(.*?)([^A-Za-z0-9+#%°]*)$", re.S)
_BREAKS = frozenset({"–", "—", "-", "|", "·", "/"})  # convention-check: allow A1
_GLUED = frozenset(".-_/\\~@#$")

SMALL_WORDS = ("a", "an", "the", "and", "but", "or", "nor", "for", "of", "to", "at", "by", "per", "via", "vs")
FLEXIBLE_WORDS = ("as", "if", "in", "on", "off", "out", "so", "up", "yet")
# Lowercase by nature: units and command names.
LOWERCASE_TERMS = (
    "mm", "cm", "km", "nm", "kg", "mg", "ms", "ns", "ps", "px", "em", "rem", "pt", "rpm", "bps", "kbps",
    "dpi", "ppm", "deg", "rad", "mil", "mils",
    "uv", "git", "pip", "npm", "marimo", "pytest", "ruff", "kicad-cli", "mkdocs", "cron", "systemd",
    "ssh", "sudo", "bash", "zsh", "gdb", "openocd", "dfu-util", "slcand", "candump",
    "cansend", "ffmpeg", "pandoc", "stdout", "stderr", "stdin", "localhost",
)  # fmt: skip


def title_case(
    text: str,
    *,
    small: frozenset[str] = frozenset(SMALL_WORDS),
    flexible: frozenset[str] = frozenset(FLEXIBLE_WORDS),
    allow: frozenset[str] = frozenset(LOWERCASE_TERMS),
) -> str:
    """A heading in Title Case as the guide defines it.

    Every word takes a capital except articles, conjunctions and prepositions
    of up to three letters (``small``), which are lowercase unless they open
    the heading, follow a dash or a colon, or close the heading. ``flexible``
    words (in, on, up, …) are prepositions in one heading and part of a verb
    in the next (Log In, Power On), so either case stands in the middle.

    Left alone: code spans, link targets, ``{{ placeholders }}`` of a
    template, anything with a digit, dot, slash or underscore in it (versions,
    file names, paths), mixed-case names (bacBus, kHz, openEMS), single
    letters, the prefix ``bac`` and names starting with ``bac-``, and the
    lowercase terms in ``allow`` (units and command names).
    """
    tokens = _HEADING_TOKEN_RE.findall(text)
    closing = [i for i, tok in enumerate(tokens) if not tok.isspace() and not tok.startswith(("](", "<"))]
    last = closing[-1] if closing else -1  # a small word closes the heading only when nothing follows it
    start = opening = True
    for i, tok in enumerate(tokens):
        if tok.isspace() or tok.startswith(("](", "<")):
            continue
        if tok.startswith(("`", "{{")):
            start = opening = False
            continue
        if tok in _BREAKS:
            start, opening = True, False
            continue
        if opening and _NUMBERING_RE.match(tok):  # section numbering, only where the heading opens
            opening = False
            continue
        opening = False
        lead, core, trail = _EDGE_RE.match(tok).groups()  # type: ignore[union-attr]
        if not core:
            continue
        if lead[-1:] not in _GLUED:  # .md, --init, ~/path and the like are not words
            tokens[i] = lead + _cased(core, start or i == last, small, flexible, allow) + trail
        start = trail.endswith(":")
    return "".join(tokens)


def _cased(core: str, edge: bool, small: frozenset[str], flexible: frozenset[str], allow: frozenset[str]) -> str:
    """One word of a heading; ``edge`` says it opens or closes the heading or a part of it."""
    if _NOT_A_WORD_RE.search(core) or not core[0].isascii() or not core[0].isalpha():
        return core
    lowered = core.lower()
    if lowered in allow or lowered == "bac" or lowered.startswith("bac-"):
        return core
    head, sep, rest = core.partition("-")
    if head.lower() in allow or not head:
        return core
    if head[0].islower():
        if any(c.isupper() for c in head) or (len(head) == 1 and head != "a"):
            return core
        if (head in small or head in flexible) and not sep and not edge:
            return core
        return head[0].upper() + head[1:] + sep + rest
    if not sep and not edge and len(head) > 1 and head == head.capitalize() and head.lower() in small:
        return head.lower()
    return core

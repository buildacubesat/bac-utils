# SPDX-License-Identifier: MIT
"""The BAC SKU scheme (Project & Tooling Guide §2.9) as a parser.

::

    bac-<cat>-<sub>-<name>-<versionstring>[-<variant>]

The closed lists are those of Tooling Guide 0.28 (2026-12-26): ``cat`` from
:data:`CATS`, ``sub`` from its cat's list in :data:`SUBS`, a name of
lowercase words joined by hyphens (no dots – a fractional form factor is
``1u5``), the hardware version string ``v<N>r<N>[.<N>]``, then at most one
token of each variant kind in :data:`VARIANT_KINDS`, in that order
(``bac-merch-shirt-galaxy-v1r0-m-eu``,
``bac-dev-str-cell-dummy-18650-v1r2-4pack``). No name token may look like a
version string. A SKU that does not match is an error, never a warning.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from bac_common.errors import BacError

__all__ = [
    "CATS",
    "SKU_PATTERN",
    "SUBS",
    "VARIANT_KINDS",
    "Sku",
    "SkuError",
    "is_sku",
    "parse_sku",
    "validate_sku",
]

_HARDWARE_SUBS = ("kit", "adcs", "bacbus", "eps", "inhibit", "mcu", "network", "panel", "rf", "sbc", "util", "str")

#: What a unit is sold as.
CATS: tuple[str, ...] = ("dev", "edu", "flight", "tool", "merch")

#: The subs each cat allows. A new sub is a guide change.
SUBS: dict[str, tuple[str, ...]] = {
    "dev": _HARDWARE_SUBS,
    "edu": _HARDWARE_SUBS,
    "flight": _HARDWARE_SUBS,
    "tool": ("debug", "fixture", "case"),
    "merch": ("shirt", "sticker", "tag"),
}

#: Variant kinds in their fixed order, each with its tokens. A pack has no token list: it is
#: ``<N>pack`` with N from 2 up.
VARIANT_KINDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("size", ("xs", "s", "m", "l", "xl", "xxl")),
    ("origin", ("eu",)),
    ("condition", ("b",)),
    ("build", ("hdr",)),
    ("pack", ()),
)

#: The guide's pattern (ASCII digits, no trailing newline). It does not check the sub against
#: its cat or the name words against the version form; :func:`parse_sku` and :func:`is_sku` do both.
SKU_PATTERN = re.compile(
    r"^bac-(?P<cat>dev|edu|flight|tool|merch)-(?P<sub>[a-z0-9]+)-"
    r"(?P<name>[a-z0-9]+(?:-[a-z0-9]+)*)-"
    r"(?P<version>v\d+r\d+(?:\.\d+)?)"
    r"(?P<variant>(?:-(?:xs|s|m|l|xl|xxl))?(?:-eu)?(?:-b)?(?:-hdr)?(?:-(?:[2-9]|[1-9]\d+)pack)?)\Z",
    re.ASCII,
)

_PACK = re.compile(r"(?:[2-9]|[1-9]\d+)pack", re.ASCII)
_PACK_LIKE = re.compile(r"\d*pack", re.ASCII)
_VERSION = re.compile(r"v\d+r\d+(?:\.\d+)?", re.ASCII)
_VERSION_LIKE = re.compile(r"v\d+r\d+", re.ASCII)
_SCHEME = "bac-<cat>-<sub>-<name>-<version>[-<variant>]"


class SkuError(BacError):
    """A SKU outside the scheme. Exit code 1: it is data, found at run time."""


@dataclass(frozen=True, slots=True)
class Sku:
    cat: str
    sub: str
    name: str
    version: str
    variant: str | None = None

    def __str__(self) -> str:
        base = f"bac-{self.cat}-{self.sub}-{self.name}-{self.version}"
        return f"{base}-{self.variant}" if self.variant else base

    @property
    def variants(self) -> tuple[str, ...]:
        return tuple(self.variant.split("-")) if self.variant else ()


def parse_sku(value: str) -> Sku:
    """Split a SKU into its fields or raise :class:`SkuError` with the reason."""
    text = value.strip()
    reason = _check(text)
    if reason:
        raise SkuError(f"SKU does not follow the scheme: {text}", reason)
    match = SKU_PATTERN.match(text)
    if match is None:  # _check is stricter than the pattern; this guards a drift between the two
        raise SkuError(f"SKU does not follow the scheme: {text}", f"Expected {_SCHEME}.")
    return Sku(match["cat"], match["sub"], match["name"], match["version"], match["variant"][1:] or None)


def validate_sku(value: str) -> str:
    """Return the SKU unchanged when it follows the scheme; raise otherwise."""
    return str(parse_sku(value))


def is_sku(value: str) -> bool:
    return not _check(value.strip())


def _check(text: str) -> str:
    """The first rule ``text`` breaks, as a sentence; empty when it is a SKU."""
    if text != text.lower():
        return "Every field is lowercase."
    if not text.startswith("bac-"):
        return "The prefix is `bac-`."
    tokens = text.split("-")
    if "" in tokens:
        return "Fields and name words are separated by single hyphens, with none at the start or end."
    if re.search(r"[^a-z0-9.-]", text):
        return "Only lowercase letters, digits and hyphens are allowed."
    cat = tokens[1]
    if cat not in CATS:
        return f"`{cat}` is not a cat; the cats are {_listed(CATS)}."
    if len(tokens) < 3:
        return f"Expected {_SCHEME}."
    sub = tokens[2]
    if sub not in SUBS[cat]:
        return f"`{sub}` is not a sub of `{cat}`; its subs are {_listed(SUBS[cat])}."
    rest = tokens[3:]
    at = [i for i, token in enumerate(rest) if _VERSION.fullmatch(token)]
    if not at:
        if any(_VERSION_LIKE.match(token) for token in rest):
            return "The version string is `v<N>r<N>[.<N>]`."
        return f"The version string `v<N>r<N>[.<N>]` is missing; expected {_SCHEME}."
    if at[-1] == 0:
        return f"The name is missing; expected {_SCHEME}."
    name, variants = rest[: at[-1]], rest[at[-1] + 1 :]
    if any(_VERSION_LIKE.match(token) for token in name):
        return "No name word may look like a version string (`v1r1`)."
    if any("." in token for token in name):
        return "A name carries no dots; write a fractional form factor as `1u5`."
    return _check_variants(variants)


def _check_variants(tokens: list[str]) -> str:
    kinds = [kind for kind, _ in VARIANT_KINDS]
    last = -1
    for token in tokens:
        if _PACK.fullmatch(token):
            kind = kinds.index("pack")
        else:
            kind = next((i for i, (_, allowed) in enumerate(VARIANT_KINDS) if token in allowed), None)
        if kind is None:
            if "." in token:
                return "Only the version string carries a dot."
            if _PACK_LIKE.fullmatch(token):
                return "A pack is `<N>pack` with N from 2 up and no leading zero; a single piece has no token."
            allowed = _listed([t for _, group in VARIANT_KINDS for t in group] + ["<N>pack"])
            return f"`{token}` is not a variant; the variants are {allowed}. A different design is a different name."
        if kind <= last:
            return f"Variants come at most once per kind, in the order {', '.join(kinds)}."
        last = kind
    return ""


def _listed(values) -> str:
    return ", ".join(f"`{v}`" for v in values)

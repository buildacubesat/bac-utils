# SPDX-License-Identifier: MIT
from __future__ import annotations

import re

import pytest

from bac_suite_db.sku import CATS, SKU_PATTERN, SUBS, VARIANT_KINDS, Sku, SkuError, is_sku, parse_sku, validate_sku

# The guide's examples (Tooling Guide 0.28, section 2.9) and the closed lists' edges.
VALID = {
    "bac-dev-kit-2u-v1r1": ("dev", "kit", "2u", "v1r1", None),
    "bac-dev-eps-main-board-v2r4": ("dev", "eps", "main-board", "v2r4", None),
    "bac-dev-sbc-cm5-carrier-board-v2r2": ("dev", "sbc", "cm5-carrier-board", "v2r2", None),
    "bac-dev-mcu-micromod-carrier-board-single-v1r1": ("dev", "mcu", "micromod-carrier-board-single", "v1r1", None),
    "bac-dev-bacbus-interconnect-25mm-v2r3": ("dev", "bacbus", "interconnect-25mm", "v2r3", None),
    "bac-dev-str-rail-2u-chamfer-v3r1": ("dev", "str", "rail-2u-chamfer", "v3r1", None),
    "bac-dev-str-rail-1u5-chamfer-v3r1": ("dev", "str", "rail-1u5-chamfer", "v3r1", None),
    "bac-dev-adcs-magnetorquer-placeholder-xy-v2r1.1": ("dev", "adcs", "magnetorquer-placeholder-xy", "v2r1.1", None),
    "bac-edu-kit-1u-v1r1": ("edu", "kit", "1u", "v1r1", None),
    "bac-flight-kit-2u-exolaunch-v1r0": ("flight", "kit", "2u-exolaunch", "v1r0", None),
    "bac-tool-debug-swd-breakout-v1r1": ("tool", "debug", "swd-breakout", "v1r1", None),
    "bac-tool-case-sustainer-1u5-v1r4": ("tool", "case", "sustainer-1u5", "v1r4", None),
    "bac-tool-case-drawer-2f-v1r4": ("tool", "case", "drawer-2f", "v1r4", None),
    "bac-tool-case-top-handle-v1r4": ("tool", "case", "top-handle", "v1r4", None),
    "bac-merch-tag-rbf-logo-v1r0": ("merch", "tag", "rbf-logo", "v1r0", None),
    "bac-merch-shirt-galaxy-v1r0-eu": ("merch", "shirt", "galaxy", "v1r0", "eu"),
    "bac-merch-shirt-galaxy-v1r0-m-eu": ("merch", "shirt", "galaxy", "v1r0", "m-eu"),
    "bac-merch-shirt-galaxy-v1r0-xxl": ("merch", "shirt", "galaxy", "v1r0", "xxl"),
    "bac-dev-eps-main-board-v2r4-b": ("dev", "eps", "main-board", "v2r4", "b"),
    "bac-dev-eps-main-board-v2r4-hdr": ("dev", "eps", "main-board", "v2r4", "hdr"),
    "bac-dev-eps-main-board-v2r4-eu-b-hdr": ("dev", "eps", "main-board", "v2r4", "eu-b-hdr"),
    "bac-merch-shirt-galaxy-v1r1-xs": ("merch", "shirt", "galaxy", "v1r1", "xs"),
    "bac-merch-sticker-logo-holographic-v1r1-3pack": ("merch", "sticker", "logo-holographic", "v1r1", "3pack"),
    "bac-dev-str-cap-screw-m3x10-a2-v1r0-10pack": ("dev", "str", "cap-screw-m3x10-a2", "v1r0", "10pack"),
    "bac-dev-str-cell-dummy-18650-v1r2-2pack": ("dev", "str", "cell-dummy-18650", "v1r2", "2pack"),
    "bac-merch-shirt-galaxy-v1r0-xs-eu-b-hdr-100pack": ("merch", "shirt", "galaxy", "v1r0", "xs-eu-b-hdr-100pack"),
}

INVALID = {
    "BAC-HW-KIT-0001-R1": "lowercase",  # the pre-1.4.0 scheme
    "bac-dev-kit-2U-v1r1": "lowercase",
    "dev-kit-2u-v1r1": "prefix",
    "": "prefix",
    "bac-hw-kit-2u-v1r1": "not a cat",
    "bac-proto-kit-2u-v1r1": "not a cat",
    "bac-dev-adc-magnetorquer-xy-2u-v2r1.1": "not a sub",  # adc is not a sub
    "bac-tool-eps-main-board-v2r4": "not a sub",  # eps belongs to the hardware cats
    "bac-merch-rbftag-logo-v1r0-m": "not a sub",
    "bac-dev-kit-2u": "missing",  # no version string
    "bac-dev-kit-2u-v1": "missing",  # revision missing
    "bac-dev-kit-2u-v1r": "missing",
    "bac-dev-kit-v1r1": "name is missing",
    "bac-dev-kit-1.5u-v1r1": "1u5",  # dots in names are gone
    "bac-edu-kit-1.5u-v2r4": "1u5",
    "bac-dev-kit-a-v1r1-x-v2r2": "version string",  # a name word like a version
    "bac-dev-kit-2u-v1r1-v2r2": "version string",
    "bac-dev-kit-2u-v1r1-": "single hyphens",
    "bac-dev-kit--2u-v1r1": "single hyphens",
    "bac-dev-kit_2u-v1r1": "Only lowercase letters",
    "bac-dev-kit-2u-v1r1-flight": "not a variant",  # a trailing build variant
    "bac-flight-kit-2u-v1r0-exolaunch": "not a variant",  # the deployer is a design
    "bac-dev-eps-buck-v1r1-no-hdr": "not a variant",
    "bac-dev-kit-2u-v1r1-B": "lowercase",
    "bac-merch-shirt-galaxy-v1r0-eu-m": "order",  # size before origin
    "bac-dev-eps-main-board-v2r4-hdr-b": "order",
    "bac-merch-shirt-galaxy-v1r0-m-l": "order",  # two sizes
    "bac-dev-eps-main-board-v2r4-b.1": "dot",
    "bac-dev-str-cap-screw-m3x10-a2-v1r0-0pack": "from 2 up",
    "bac-dev-str-cap-screw-m3x10-a2-v1r0-1pack": "from 2 up",
    "bac-dev-str-cap-screw-m3x10-a2-v1r0-04pack": "from 2 up",
    "bac-dev-str-cap-screw-m3x10-a2-v1r0-pack": "from 2 up",
    "bac-dev-str-cap-screw-m3x10-a2-v1r0-10packs": "not a variant",
    "bac-dev-str-cap-screw-m3x10-a2-v1r0-10pack-hdr": "order",  # pack is last
    "bac-dev-str-cap-screw-m3x10-a2-v1r0-4pack-10pack": "order",  # two packs
    "bac-merch-shirt-galaxy-v1r1-xs-s": "order",
    "rbf-tag-v1r2-red": "prefix",  # the merch SKUs from before the scheme
    "shirt-ngc-1232-v1r1-XS": "lowercase",
    "bac-dev-kit-v1r1x-v1r1": "version string",  # a name word that starts like one
    "bac-dev-kit-2u-v\u0661r1": "Only lowercase letters",  # an Arabic-Indic digit
}


@pytest.mark.parametrize(("sku", "fields"), list(VALID.items()))
def test_valid_skus_parse_into_fields(sku, fields):
    parsed = parse_sku(sku)
    assert (parsed.cat, parsed.sub, parsed.name, parsed.version, parsed.variant) == fields
    assert str(parsed) == sku
    assert validate_sku(sku) == sku
    assert is_sku(sku)
    assert SKU_PATTERN.match(sku)


@pytest.mark.parametrize(("sku", "reason"), list(INVALID.items()))
def test_invalid_skus_raise_with_the_rule(sku, reason):
    assert not is_sku(sku)
    with pytest.raises(SkuError) as info:
        parse_sku(sku)
    assert info.value.exit_code == 1
    assert reason in info.value.detail


@pytest.mark.parametrize("sku", list(INVALID))
def test_refused_skus_fail_the_pattern_or_one_of_its_two_extra_checks(sku):
    match = SKU_PATTERN.match(sku)
    if match:
        name_like_version = any(re.match(r"v\d+r\d+", word) for word in match["name"].split("-"))
        assert match["sub"] not in SUBS[match["cat"]] or name_like_version


def test_closed_lists_are_the_spec():
    assert CATS == ("dev", "edu", "flight", "tool", "merch")
    assert set(SUBS) == set(CATS)
    assert SUBS["dev"] == SUBS["edu"] == SUBS["flight"]
    assert "util" in SUBS["dev"] and "str" in SUBS["dev"] and "adc" not in SUBS["dev"]
    assert [kind for kind, _ in VARIANT_KINDS] == ["size", "origin", "condition", "build", "pack"]
    assert dict(VARIANT_KINDS)["size"] == ("xs", "s", "m", "l", "xl", "xxl")


def test_variants_split_into_tokens():
    assert parse_sku("bac-merch-shirt-galaxy-v1r0-m-eu").variants == ("m", "eu")
    assert parse_sku("bac-merch-shirt-galaxy-v1r0-m-3pack").variants == ("m", "3pack")
    assert parse_sku("bac-dev-kit-2u-v1r1").variants == ()


def test_whitespace_is_tolerated_around_the_sku():
    assert parse_sku("  bac-dev-kit-2u-v1r1\n") == Sku("dev", "kit", "2u", "v1r1")


def test_the_exported_pattern_takes_ascii_digits_and_no_trailing_newline():
    assert SKU_PATTERN.match("bac-dev-kit-2u-v1r1")
    assert not SKU_PATTERN.match("bac-dev-kit-2u-v1r1\n")
    assert not SKU_PATTERN.match("bac-dev-kit-2u-v\u0661r1")

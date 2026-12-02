# SPDX-License-Identifier: MIT
"""Build settings from environment variables.

``freecadcmd`` passes command-line arguments to its own parser, so builds take their settings from the
environment instead: ``PART=rail VARIANT=3U-chamfer FINISH=dev freecadcmd build.py``.
"""

from __future__ import annotations

import os

__all__ = ["SettingError", "env_str", "env_float", "env_int", "env_bool", "env_choice", "env_list"]


class SettingError(ValueError):
    """An environment setting has a value the build can't use."""


def env_str(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        raise SettingError(f"{name}={raw!r} is not a number") from None


def env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        raise SettingError(f"{name}={raw!r} is not an integer") from None


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    key = raw.strip().lower()
    if key in ("1", "true", "yes", "on"):
        return True
    if key in ("0", "false", "no", "off"):
        return False
    raise SettingError(f"{name}={raw!r} is not a yes/no value")


def env_choice(name: str, choices, default: str) -> str:
    value = env_str(name, default)
    if value not in choices:
        raise SettingError("{}={!r}: choose one of {}".format(name, value, ", ".join(choices)))
    return value


def env_list(name: str, default=()) -> list[str]:
    """comma-separated list; empty entries dropped"""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return list(default)
    return [x.strip() for x in raw.split(",") if x.strip()]

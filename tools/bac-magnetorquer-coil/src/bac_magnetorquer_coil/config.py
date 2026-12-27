# SPDX-License-Identifier: MIT
"""Parameters, loaded from TOML and overridable as dotted key=value pairs."""

from __future__ import annotations

import copy
import json
import tomllib
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any

# Spellings of a tab edge read besides the letter form.
EDGE_ALIASES = {"x-": "xm", "x+": "xp"}


@dataclass
class BoardCfg:
    preset: str = "magnetorquer-xy-2u-v1r2"
    file: str = ""  # .kicad_pcb or board .json, overrides preset
    thickness: float = 0.0  # mm, 0 = take it from the board


@dataclass
class Tab:
    """Tab on a long inside edge of the aperture, carrying a contact pad."""

    name: str = "a"
    edge: str = "xm"  # "xm" or "xp" long inside edge
    along: float = 15.8  # mm from the board center along the long axis
    width: float = 8.0  # along the edge
    depth: float = 4.0  # into the aperture
    pad_inset: float = 2.0  # pad center, measured from the aperture edge
    pad_diameter: float = 1.5


@dataclass
class Keepout:
    """Extra area the coil has to route around (relief hole, connector, pad)."""

    shape: str = "circle"  # "circle" or "rect"
    x: float = 0.0
    y: float = 0.0
    d: float = 0.0  # circle diameter
    w: float = 0.0  # rect size along x
    h: float = 0.0  # rect size along y
    note: str = ""


@dataclass
class Coil:
    track_width: float = 0.20
    track_spacing: float = 0.15
    layers: int = 4
    copper_outer_um: float = 35.0
    copper_inner_um: float = 35.0
    margin_outer: float = 1.2  # copper to board edge
    margin_inner: float = 1.2  # copper to aperture edge
    hole_clearance: float = 0.3  # copper to mounting hole pad
    keepout_clearance: float = 0.2  # copper to a [[keepouts]] area
    corner_radius: float = 1.0  # smallest centerline radius
    max_turns: int = 0  # per layer, 0 = as many as fit
    pack: str = "outer"  # "outer": hug the board edge, "inner": hug the aperture
    direction: str = "ccw"  # current sense seen from the front, MTQ_A to MTQ_B
    start_side: str = "inner"  # which edge of the winding MTQ_A enters on
    jog_length: float = 3.0  # length over which a turn steps to the next one


@dataclass
class Via:
    drill: float = 0.3
    diameter: float = 0.6


@dataclass
class Terminal:
    tab: str = ""  # tab name; "" on mtq_b ends the winding after full turns, next to MTQ_A
    offset: float = 0.0  # along the long axis from the tab's pad
    x: float | None = None  # explicit pad position instead of a tab
    y: float | None = None


@dataclass
class Drive:
    voltage: float = 5.0
    target_dipole: float = 0.1  # A·m², checked at environment.temp_max_c
    driver_resistance: float = 0.0  # ohm, both bridge switches
    current_limit: float = 0.0  # A, 0 = none
    duty: float = 1.0  # average on-fraction, for heating


@dataclass
class Environment:
    temp_c: float = 20.0
    temp_min_c: float = -40.0
    temp_max_c: float = 85.0
    field_ut: float = 40.0  # reference field for the torque figure
    emissivity: float = 0.85
    sink_temp_c: float = 20.0
    radiating_faces: float = 1.0  # 1 = one face sees the sink, 2 = both


@dataclass
class Fab:
    min_track: float = 0.10
    min_space: float = 0.10
    edge_clearance: float = 0.30  # copper to routed edge


@dataclass
class Config:
    board: BoardCfg = field(default_factory=BoardCfg)
    tabs: list[Tab] = field(default_factory=lambda: [Tab(name="a", edge="xm"), Tab(name="b", edge="xp")])
    keepouts: list[Keepout] = field(default_factory=list)
    coil: Coil = field(default_factory=Coil)
    via: Via = field(default_factory=Via)
    mtq_a: Terminal = field(default_factory=lambda: Terminal(tab="a"))
    mtq_b: Terminal = field(default_factory=lambda: Terminal(tab="b"))
    drive: Drive = field(default_factory=Drive)
    environment: Environment = field(default_factory=Environment)
    fab: Fab = field(default_factory=Fab)

    def with_overrides(self, pairs: dict[str, Any]) -> Config:
        cfg = copy.deepcopy(self)
        for key, value in pairs.items():
            set_key(cfg, key, value)
        cfg.validate()
        return cfg

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def validate(self) -> None:
        c = self.coil
        if c.track_width <= 0 or c.track_spacing <= 0:
            raise ValueError("coil.track_width and coil.track_spacing must be > 0")
        if c.layers < 1:
            raise ValueError("coil.layers must be >= 1")
        for key, allowed in (
            ("pack", ("outer", "inner")),
            ("direction", ("ccw", "cw")),
            ("start_side", ("inner", "outer")),
        ):
            if getattr(c, key) not in allowed:
                raise ValueError(f"coil.{key} must be one of {allowed}")
        if c.jog_length < 2 * (c.track_width + c.track_spacing):
            raise ValueError("coil.jog_length must be at least two track pitches")
        names = [t.name for t in self.tabs]
        if len(set(names)) != len(names):
            raise ValueError("tab names must be unique")
        for t in self.tabs:
            t.edge = EDGE_ALIASES.get(t.edge.lower(), t.edge.lower())
            if t.edge not in ("xm", "xp"):
                raise ValueError(f"tab '{t.name}': edge must be 'xm' or 'xp'")
        for label, term in (("mtq_a", self.mtq_a), ("mtq_b", self.mtq_b)):
            if term.tab and term.tab not in names:
                raise ValueError(f"{label}.tab '{term.tab}' is not a defined tab")


_LISTS = {"tabs": Tab, "keepouts": Keepout}
# What a saved profile carries besides the settings (Tooling Guide 2.7.1).
PROFILE_KEYS = ("name", "tool", "tool_version", "results")


def _fill(obj: Any, data: dict[str, Any], path: str) -> None:
    known = {f.name: f for f in fields(obj)}
    for key, value in data.items():
        if key not in known:
            raise ValueError(f"unknown setting '{path}{key}'")
        current = getattr(obj, key)
        if key in _LISTS and not path:
            setattr(obj, key, [_make(_LISTS[key], item, f"{key}.") for item in value])
        elif is_dataclass(current):
            _fill(current, value, f"{path}{key}.")
        else:
            setattr(obj, key, value)


def _make(cls: type, data: dict[str, Any], path: str) -> Any:
    obj = cls()
    _fill(obj, data, path)
    return obj


def parse_value(text: str) -> Any:
    low = text.strip().lower()
    if low in ("true", "false"):
        return low == "true"
    for cast in (int, float):
        try:
            return cast(text)
        except ValueError:
            pass
    return text.strip().strip("\"'")


def set_key(cfg: Config, key: str, value: Any) -> None:
    """Set 'coil.track_width' or 'tabs.a.along' (list items by name or index)."""
    obj: Any = cfg
    parts = key.split(".")
    for part in parts[:-1]:
        if isinstance(obj, list):
            match = [o for o in obj if getattr(o, "name", None) == part]
            if match:
                obj = match[0]
            elif part.isdigit() and int(part) < len(obj):
                obj = obj[int(part)]
            else:
                raise ValueError(f"no item '{part}' in '{key}'")
        elif hasattr(obj, part):
            obj = getattr(obj, part)
        else:
            raise ValueError(f"unknown setting '{key}'")
    if isinstance(obj, list) or not hasattr(obj, parts[-1]):
        raise ValueError(f"unknown setting '{key}'")
    current = getattr(obj, parts[-1])
    if isinstance(current, bool):
        value = bool(value)
    elif isinstance(current, int) and not isinstance(value, bool):
        if float(value) != int(float(value)):
            raise ValueError(f"'{key}' takes a whole number")
        value = int(float(value))
    elif isinstance(current, float):
        value = float(value)
    setattr(obj, parts[-1], value)


def config_from_dict(
    data: dict[str, Any], base_dir: str | Path | None = None, overrides: dict[str, Any] | None = None
) -> Config:
    """Defaults, then the TOML tables, then dotted overrides. A relative board.file is taken from base_dir."""
    cfg = Config()
    _fill(cfg, {k: v for k, v in data.items() if k not in PROFILE_KEYS}, "")
    if base_dir and cfg.board.file and not Path(cfg.board.file).is_absolute():
        cfg.board.file = str(Path(base_dir) / cfg.board.file)
    for key, value in (overrides or {}).items():
        set_key(cfg, key, value)
    cfg.validate()
    return cfg


def load_config(path: str | Path | None = None, overrides: dict[str, Any] | None = None) -> Config:
    data: dict[str, Any] = {}
    if path:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    return config_from_dict(data, Path(path).parent if path else None, overrides)


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    return json.dumps(str(value), ensure_ascii=False)


def to_toml(cfg: Config, header: dict[str, str] | None = None) -> str:
    """The settings as a file ``load_config`` reads back; ``header`` adds top-level keys such as ``name``."""
    blocks = ["\n".join(f"{k} = {_toml_value(v)}" for k, v in header.items())] if header else []
    for key, value in cfg.to_dict().items():
        items = value if isinstance(value, list) else [value]
        title = f"[[{key}]]" if isinstance(value, list) else f"[{key}]"
        for item in items:
            blocks.append("\n".join([title, *(f"{k} = {_toml_value(v)}" for k, v in item.items() if v is not None)]))
    return "\n\n".join(blocks) + "\n"

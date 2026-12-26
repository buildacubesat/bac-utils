# SPDX-License-Identifier: MIT
"""Electrical and magnetic figures of a layout."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

import numpy as np

from .config import Config
from .geometry import Layout, build_layout, clearances

RHO_CU_20 = 1.724e-8  # ohm m, annealed copper
ALPHA_CU = 0.00393  # 1/K
DENSITY_CU = 8960.0  # kg/m3
MU0 = 4e-7 * math.pi
SIGMA_SB = 5.670374e-8


@dataclass
class Result:
    turns_per_layer: int = 0
    layers: int = 0
    turns_effective: float = 0.0
    track_length_m: float = 0.0
    area_m2: float = 0.0  # sum of enclosed areas, all turns and layers
    resistance_ohm: float = 0.0
    resistance_cold_ohm: float = 0.0
    resistance_hot_ohm: float = 0.0
    current_a: float = 0.0
    current_limited: bool = False
    dipole_am2: float = 0.0
    dipole_cold_am2: float = 0.0
    dipole_hot_am2: float = 0.0
    dipole_target_am2: float = 0.0
    target_fraction: float = 0.0  # dipole / target at temp_c
    target_fraction_hot: float = 0.0  # at temp_max_c, the worst case under voltage drive
    power_at_target_w: float = 0.0  # average power pulsed down to the target; 0 when it is out of reach
    power_w: float = 0.0
    dipole_per_watt: float = 0.0
    dipole_per_sqrt_watt: float = 0.0
    current_density_a_mm2: float = 0.0
    inductance_mh: float = 0.0
    time_constant_ms: float = 0.0
    torque_unm: float = 0.0
    copper_mass_g: float = 0.0
    temp_rise_k: float = 0.0
    min_gap_mm: float = 0.0
    vias: int = 0
    stop_reason: str = ""
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def copper_thickness_m(cfg: Config, layer: int) -> float:
    outer = layer in (0, cfg.coil.layers - 1)
    return (cfg.coil.copper_outer_um if outer else cfg.coil.copper_inner_um) * 1e-6


def path_length(path: np.ndarray) -> float:
    return float(np.linalg.norm(np.diff(path, axis=0), axis=1).sum())


def enclosed_area(points: np.ndarray) -> float:
    """Signed area of the closed polygon through the points, ccw positive."""
    x, y = points[:, 0], points[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def loop_inductance(a: float, b: float, r: float) -> float:
    """Rectangular loop a x b of a conductor with mean geometric distance r, in H."""
    d = math.hypot(a, b)
    return (MU0 / math.pi) * (
        a * math.log(2 * a / r)
        + b * math.log(2 * b / r)
        + 2 * d
        - a * math.asinh(a / b)
        - b * math.asinh(b / a)
        - 2 * (a + b)
    )


def _resistance(lengths: list[float], cfg: Config, temp_c: float) -> float:
    rho = RHO_CU_20 * (1 + ALPHA_CU * (temp_c - 20.0))
    w = cfg.coil.track_width * 1e-3
    return sum(rho * length / (w * copper_thickness_m(cfg, i)) for i, length in enumerate(lengths))


def _current(cfg: Config, resistance: float) -> tuple[float, bool]:
    i = cfg.drive.voltage / (resistance + cfg.drive.driver_resistance)
    if cfg.drive.current_limit and i > cfg.drive.current_limit:
        return cfg.drive.current_limit, True
    return i, False


def evaluate(cfg: Config, layout: Layout | None = None) -> Result:
    lay = layout or build_layout(cfg)
    res = Result(
        turns_per_layer=lay.turns_per_layer,
        layers=cfg.coil.layers,
        vias=len(lay.vias),
        stop_reason=lay.stop_reason,
        warnings=list(lay.warnings),
    )
    if not lay.paths:
        return res
    env, coil = cfg.environment, cfg.coil
    lengths = [path_length(p) * 1e-3 for p in lay.paths]
    res.track_length_m = sum(lengths)

    area_mm2 = abs(enclosed_area(np.vstack(lay.paths)))
    res.area_m2 = area_mm2 * 1e-6
    ring_areas = [abs(enclosed_area(r[:-1])) for r in lay.rings]
    mean_ring = float(np.mean(ring_areas))
    res.turns_effective = area_mm2 / mean_ring

    res.resistance_ohm = _resistance(lengths, cfg, env.temp_c)
    res.resistance_cold_ohm = _resistance(lengths, cfg, env.temp_min_c)
    res.resistance_hot_ohm = _resistance(lengths, cfg, env.temp_max_c)
    res.current_a, res.current_limited = _current(cfg, res.resistance_ohm)
    res.dipole_am2 = res.current_a * res.area_m2
    res.dipole_cold_am2 = _current(cfg, res.resistance_cold_ohm)[0] * res.area_m2
    res.dipole_hot_am2 = _current(cfg, res.resistance_hot_ohm)[0] * res.area_m2
    res.power_w = res.current_a**2 * (res.resistance_ohm + cfg.drive.driver_resistance)
    res.dipole_target_am2 = cfg.drive.target_dipole
    if cfg.drive.target_dipole > 0:
        res.target_fraction = res.dipole_am2 / cfg.drive.target_dipole
        res.target_fraction_hot = res.dipole_hot_am2 / cfg.drive.target_dipole
        if res.target_fraction >= 1:
            res.power_at_target_w = res.power_w / res.target_fraction
    res.dipole_per_watt = res.dipole_am2 / res.power_w
    res.dipole_per_sqrt_watt = res.dipole_am2 / math.sqrt(res.power_w)
    thinnest = min(copper_thickness_m(cfg, i) for i in range(coil.layers))
    res.current_density_a_mm2 = res.current_a / (coil.track_width * thinnest * 1e3)
    res.torque_unm = res.dipole_am2 * env.field_ut

    spans = np.array([[r[:, 0].max() - r[:, 0].min(), r[:, 1].max() - r[:, 1].min()] for r in lay.rings])
    a, b = (float(v) for v in spans.mean(axis=0))
    scale = math.sqrt(mean_ring / (a * b))
    build = lay.turns_per_layer * (coil.track_width + coil.track_spacing)
    height = (lay.board.thickness if coil.layers > 1 else 0.0) + thinnest * 1e3
    gmd = 0.2235 * (build + height)
    henry = res.turns_effective**2 * loop_inductance(a * scale * 1e-3, b * scale * 1e-3, gmd * 1e-3)
    res.inductance_mh = henry * 1e3
    res.time_constant_ms = henry / (res.resistance_ohm + cfg.drive.driver_resistance) * 1e3

    res.copper_mass_g = sum(
        length * coil.track_width * 1e-3 * copper_thickness_m(cfg, i) * DENSITY_CU * 1e3
        for i, length in enumerate(lengths)
    )
    radiating = lay.material.area * 1e-6 * env.radiating_faces
    sink = env.sink_temp_c + 273.15
    hot = (sink**4 + res.power_w * cfg.drive.duty / (env.emissivity * SIGMA_SB * radiating)) ** 0.25
    res.temp_rise_k = hot - sink

    res.min_gap_mm = clearances(lay).get("turn_to_turn", coil.track_spacing)
    return res

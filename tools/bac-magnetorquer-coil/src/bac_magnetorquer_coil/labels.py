# SPDX-License-Identifier: MIT
"""Display names and units of settings and figures, for tables, plots and the notebook."""

from __future__ import annotations

SETTINGS: dict[str, tuple[str, str]] = {
    "coil.track_width": ("Track Width", "mm"),
    "coil.track_spacing": ("Track Spacing", "mm"),
    "coil.layers": ("Layers", ""),
    "coil.max_turns": ("Turns per Layer, Limit", ""),
    "coil.margin_outer": ("Margin to Board Edge", "mm"),
    "coil.margin_inner": ("Margin to Aperture", "mm"),
    "coil.copper_outer_um": ("Outer Copper", "µm"),
    "coil.copper_inner_um": ("Inner Copper", "µm"),
    "coil.hole_clearance": ("Clearance to Hole Pads", "mm"),
    "coil.corner_radius": ("Corner Radius", "mm"),
    "coil.jog_length": ("Jog Length", "mm"),
    "drive.voltage": ("Supply Voltage", "V"),
    "drive.driver_resistance": ("Driver Resistance", "Ω"),
    "environment.temp_c": ("Temperature", "°C"),
}

# Figure: name, unit, factor from the result's unit to the one shown.
FIGURES: dict[str, tuple[str, str, float]] = {
    "dipole_am2": ("Dipole Moment", "A·m²", 1.0),
    "dipole_hot_am2": ("Dipole Moment, Hot", "A·m²", 1.0),
    "dipole_cold_am2": ("Dipole Moment, Cold", "A·m²", 1.0),
    "target_fraction_hot": ("Share of Target, Hot", "%", 100.0),
    "power_w": ("Power", "mW", 1e3),
    "current_a": ("Current", "mA", 1e3),
    "resistance_ohm": ("Resistance", "Ω", 1.0),
    "turns_per_layer": ("Turns per Layer", "", 1.0),
    "dipole_per_watt": ("Dipole Moment per Watt", "A·m²/W", 1.0),
    "dipole_per_sqrt_watt": ("Dipole Moment per √Watt", "A·m²/√W", 1.0),
    "torque_unm": ("Torque", "µN·m", 1.0),
    "track_length_m": ("Track Length", "m", 1.0),
    "inductance_mh": ("Inductance", "mH", 1.0),
    "copper_mass_g": ("Copper Mass", "g", 1.0),
    "temp_rise_k": ("Temperature Rise", "K", 1.0),
}


def setting_label(key: str) -> str:
    """``Track Width (mm)``; a setting without an entry keeps its key."""
    name, unit = SETTINGS.get(key, (key, ""))
    return f"{name} ({unit})" if unit else name


def figure_label(key: str) -> str:
    name, unit, _ = FIGURES.get(key, (key, "", 1.0))
    return f"{name} ({unit})" if unit else name


def figure_scale(key: str) -> float:
    return FIGURES[key][2] if key in FIGURES else 1.0

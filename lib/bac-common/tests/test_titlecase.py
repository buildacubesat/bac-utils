# SPDX-License-Identifier: MIT
"""Title Case as the guide defines it; bac-convention-check tests the long tail of cases."""

import pytest

from bac_common.titlecase import title_case


@pytest.mark.parametrize(
    ("text", "fixed"),
    [
        ("CAN FD transceiver, 3.3 V", "CAN FD Transceiver, 3.3 V"),
        ("`charger-wqfn16` – 1 to 2 cell Li-ion charger", "`charger-wqfn16` – 1 to 2 Cell Li-ion Charger"),
        (
            "32.768 kHz CMOS oscillator, 2.5 × 2.0 mm (M.2 SUSCLK, IMU clock)",
            "32.768 kHz CMOS Oscillator, 2.5 × 2.0 mm (M.2 SUSCLK, IMU Clock)",
        ),
        ("ideal diode with OVP", "Ideal Diode With OVP"),
        ("3.2 the plan for a tool", "3.2 The Plan for a Tool"),
        ("Simulation report – {{ name }}", "Simulation Report – {{ name }}"),
        ("bac ICs catalog showcase", "bac ICs Catalog Showcase"),
    ],
)
def test_title_case(text, fixed):
    assert title_case(text) == fixed
    assert title_case(fixed) == fixed

# SPDX-License-Identifier: MIT
"""Regression checks for bac_power_budget.py against the 0.6.0 notebook (README §3, numbers at the defaults, 525 km).

From the bac-utils root: uv run pytest notebooks/bac-power-budget -q
"""

import re
import tomllib

import pytest

import notebook_harness

NOTEBOOK = notebook_harness.notebook_path("bac_power_budget")
MOD, OUT, D = notebook_harness.run(NOTEBOOK)


def _run(profile_toml: str) -> dict:
    return notebook_harness.run(NOTEBOOK, profile_toml)[2]


def test_version_and_defaults():
    assert D["TOOL_VERSION"] == "0.6.0"
    assert D["profile_tool"] == "bac_power_budget"
    assert D["station_name"] == "Bern" and D["target_name"] == "Bern"
    assert not D["profile_warnings"]


def test_bac_profile_energy_balance():
    """525 km SSO, LTAN 10:30 (LTDN 22:30), epoch 2027-06-21, two days, tumbling, 2S2P modules as shipped."""
    assert D["gen_wh_day"] == pytest.approx(51.1, abs=0.05)
    assert D["sched_wh_day"] == pytest.approx(89.0, abs=0.1)
    assert D["requested_margin_w"] == pytest.approx(-1.58, abs=0.01)
    assert D["margin_w"] == pytest.approx(-0.32, abs=0.01)
    assert D["min_soc"] == pytest.approx(0.39, abs=0.005)
    assert D["safe_hours"] == pytest.approx(22.3, abs=0.1)
    assert D["eclipse_fraction"] == pytest.approx(0.36, abs=0.005)
    assert D["cw_wh_day"] == pytest.approx(5.76, abs=0.01)
    assert D["sustainable_pass_min"] == 0.0 and D["sustainable_frames"] == 0.0  # nominal watts alone exceed generation


def test_pack_and_charger_headroom():
    assert D["pack_wh"] == pytest.approx(50.9, abs=0.05)
    assert D["usable_wh"] == pytest.approx(15.3, abs=0.05)
    assert D["module_vmpp_hot"] == pytest.approx(10.0, abs=0.05)
    assert D["float_v"] == pytest.approx(8.4)
    assert D["module_vmpp_hot"] < D["float_v"] + 3.3  # the LTM8062 headroom callout fires on the shipped profile


def test_pass_statistics_single_phase():
    assert D["passes_per_day"] == pytest.approx(3.0, abs=0.01)
    assert D["period_min"] == pytest.approx(94.99, abs=0.01)


def test_mode_totals_are_ordered():
    t = D["mode_total_w"]
    assert t["Degraded"] < t["Safe"] < t["Nominal"] < t["Pass"] < t["Payload"]


def test_profile_export_contract():
    p = tomllib.loads(D["profile_toml"])
    assert p["tool"] == "bac_power_budget"
    assert p["tool_version"] == "0.6.0"
    assert p["loads"], "the loads travel as [[loads]] tables"
    assert "power_budget" in p["results"]
    d2 = _run(D["profile_toml"])
    assert d2["profile_tool"] == "bac_power_budget"
    assert d2["gen_wh_day"] == pytest.approx(D["gen_wh_day"], rel=1e-6)
    assert d2["margin_w"] == pytest.approx(D["margin_w"], rel=1e-6)


def test_generic_profile():
    d = _run(D["PROFILE_GENERIC"])
    assert d["profile_tool"] == "bac_power_budget"
    assert d["gen_wh_day"] == pytest.approx(28.04, abs=0.01)
    assert d["form_factor"] == "1U" and d["total_modules"] == 4
    radio = next(row for row in d["loads"] if row["name"] == "UHF transceiver")
    assert radio["w"]["Pass"] == pytest.approx(2.44)  # 80% of 3.0 W and 20% of 0.2 W, the profile's own draws
    assert len(d["loads"]) == len(tomllib.loads(D["PROFILE_GENERIC"])["loads"])


def test_shipped_panels_and_body():
    assert D["form_factor"] == "1.5U" and D["size_cm"] == (10.0, 10.0, 17.02)
    assert [(p["face"], p["area_cm2"], p["modules"]) for p in D["panels"]] == [
        (f, 150.0, 3) for f in ("xp", "xm", "yp", "ym")
    ]
    assert not D["invalid_panels"] and not D["panels_too_small"] and not D["faces_overfull"]
    p = tomllib.loads(D["profile_toml"])
    assert p["spacecraft"] == {"form_factor": "1.5U", "size_x_cm": 10.0, "size_y_cm": 10.0, "size_z_cm": 17.02}
    assert p["panels"][0] == {"name": "Side panel Xp", "face": "xp", "area_cm2": 150.0, "deployed": False}
    assert p["generation"]["attitude"] == "tumbling"
    assert not {"cubesat", "faces_x", "modules_per_z_face"} & set(p["generation"])


def _legacy(attitude: str, z_modules: int = 0, faces_x: bool = True) -> str:
    """The panel keys as 0.5.9 wrote them, on a 1.5U with 0.5U modules."""
    return f"""
tool = "bac_power_budget"
[generation]
cubesat = "1.5U"
module_u = 0.5
faces_x = {str(faces_x).lower()}
faces_y = true
faces_z = {str(z_modules > 0).lower()}
modules_per_z_face = {z_modules}
attitude = "{attitude}"
"""


# Generation of the 0.5.9 notebook for the same settings.
@pytest.mark.parametrize(
    ("profile", "attitude", "modules", "gen_wh_day"),
    [
        (_legacy("Tumbling"), "tumbling", 12, 51.1098),
        (_legacy("Nadir-pointed", 2), "nadir_zm", 16, 70.6259),
        (_legacy("Sun-pointed"), "sun_xp", 12, 51.1098),
        (_legacy("Sun-pointed", 4, faces_x=False), "sun_zp", 14, 68.1464),
    ],
)
def test_profiles_from_before_0_6_0_keep_their_figures(profile, attitude, modules, gen_wh_day):
    d = _run(profile)
    assert not d["profile_warnings"]
    assert d["ui_attitude"].value == attitude
    assert d["total_modules"] == modules
    assert d["gen_wh_day"] == pytest.approx(gen_wh_day, abs=1e-3)


PANELS = """
tool = "bac_power_budget"
[spacecraft]
form_factor = "3U"
[generation]
module_u = 0.5
attitude = "sun_zp"
[[deployables]]
name = "Solar wings"
shape = "panel"
count = 2
width_cm = 10.0
length_cm = 30.0
deployed = true
[[panels]]
name = "Solar wings"
face = "zp"
[[panels]]
name = "Lid"
face = "Zp"
area_cm2 = 120
[[panels]]
name = "Sliver"
face = "ym"
area_cm2 = 40
[[panels]]
name = "Nowhere"
face = "+X"
area_cm2 = 100
"""


def test_panels_take_area_and_state_from_the_deployable_of_the_same_name():
    d = _run(PANELS)
    wings = d["panels"][0]
    assert (wings["area_cm2"], wings["deployed"], wings["modules"]) == (600.0, True, 12)
    assert d["faces_overfull"] == {"zp": 120.0}  # the lid alone; the wings stand clear of the body
    assert d["panels_too_small"] == ["Sliver"]
    assert d["invalid_panels"] == ["Nowhere, face +x"]
    assert not d["panel_mismatches"]
    assert d["total_modules"] == 14


def test_panel_and_deployable_that_disagree_are_reported():
    d = _run(PANELS.replace('face = "zp"\n', 'face = "zp"\narea_cm2 = 700\ndeployed = false\n', 1))
    assert len(d["panel_mismatches"]) == 2


def test_empty_panel_table_survives_the_round_trip():
    d = _run('tool = "bac_power_budget"\npanels = []\n')
    assert d["panels"] == [] and d["gen_wh_day"] == 0
    assert _run(d["profile_toml"])["panels"] == []


def test_unknown_attitude_and_form_factor_fall_back():
    d = _run('tool = "bac_power_budget"\n[spacecraft]\nform_factor = "5U"\n[generation]\nattitude = "nadir_xp"\n')
    assert d["form_factor"] == "1.5U" and d["ui_attitude"].value == "tumbling"
    assert len(d["profile_warnings"]) == 2


def test_axes_are_in_letter_form():
    """Tooling Guide §2.6: Xp and Xm, never +X."""
    assert not re.search(r"[+–-][XYZ]\b", D["profile_toml"] + D["report_md"])


def test_bad_loads_and_thresholds_are_reported():
    toml = (
        D["profile_toml"]
        + """
[[loads]]
consumer = "Broken"
node = "medium"
rail = "5V"
peak_w = 1.0
safe_w = -1
nominal_w = "many"
pass_w = 0
payload_w = 0
degraded_w = 0
"""
    )
    d = _run(toml)
    assert d["invalid_loads"]


def test_example_profiles_are_the_shipped_ones():
    examples = NOTEBOOK.parent / "examples"
    shipped = {"bac-demo-1u5": D["PROFILE_BAC"], "generic-1u": D["PROFILE_GENERIC"]}
    for slug, text in shipped.items():
        on_disk = (examples / f"bac-power-budget-profile-{slug}.toml").read_text(encoding="utf-8")
        assert on_disk.strip() == text.strip()

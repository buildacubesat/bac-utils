# SPDX-License-Identifier: MIT
from types import SimpleNamespace

import pytest

from bac_cad import fingerprint, settings

PRINT = {
    "solids": 1,
    "volume": 9563.5,
    "area": 4211.2,
    "bbox": [-50.0, 37.5, -56.75, -37.5, 50.0, 56.75],
    "center_of_mass": [-44.31, 44.31, 0.0],
    "faces": {"Cylinder": 66, "Plane": 170},
}


def test_env_settings(monkeypatch):
    monkeypatch.setenv("VARIANT", " 3U-chamfer ")
    monkeypatch.setenv("COATING", "12.5")
    monkeypatch.setenv("STL", "yes")
    monkeypatch.setenv("FORMATS", "step, stl,,3mf")
    assert settings.env_str("VARIANT") == "3U-chamfer"
    assert settings.env_float("COATING", 0.0) == 12.5
    assert settings.env_bool("STL") is True
    assert settings.env_list("FORMATS") == ["step", "stl", "3mf"]
    assert settings.env_int("MISSING", 3) == 3
    with pytest.raises(settings.SettingError):
        settings.env_choice("VARIANT", ["1U-chamfer"], "1U-chamfer")


def test_fingerprint_compare(tmp_path):
    assert fingerprint.compare(PRINT, dict(PRINT)) == []
    moved = dict(PRINT, bbox=[-50.0, 37.5, -56.75, -37.5, 50.0, 56.76])
    assert fingerprint.compare(PRINT, moved) == [f"bbox: {PRINT['bbox']} -> {moved['bbox']}"]
    assert fingerprint.compare(PRINT, dict(PRINT, volume=9563.5 + 1e-4)) == []
    # the EPS Heatsink Upper v1r3 STEP: its box 0.00011 mm off after the round trip is the same part
    box = PRINT["bbox"]
    assert fingerprint.compare(PRINT, dict(PRINT, bbox=[box[0] + 0.00011, *box[1:]])) == []
    assert fingerprint.compare(PRINT, dict(PRINT, bbox=[box[0] + 0.0011, *box[1:]])) != []
    assert len(fingerprint.compare(PRINT, dict(PRINT, volume=9564.0, faces={"Plane": 170}))) == 2
    path = tmp_path / "rail.json"
    fingerprint.dump(path, {"1U-chamfer": PRINT})
    assert fingerprint.load(path) == {"1U-chamfer": PRINT}
    assert fingerprint.load(tmp_path / "none.json") == {}


def _solid(volume, center):
    return SimpleNamespace(Volume=volume, CenterOfMass=SimpleNamespace(x=center[0], y=center[1], z=center[2]))


def _compound(solids, box_center=(9.0, 9.0, 9.0)):
    # like a Part.Compound in FreeCAD 1.1: Solids, Volume and BoundBox, but no CenterOfMass
    bb = SimpleNamespace(
        XMin=0.0, YMin=0.0, ZMin=0.0, XMax=4.0, YMax=2.0, ZMax=2.0,
        Center=SimpleNamespace(x=box_center[0], y=box_center[1], z=box_center[2]),
    )  # fmt: skip
    face = SimpleNamespace(Surface=type("Plane", (), {})())
    return SimpleNamespace(Solids=solids, Volume=sum(s.Volume for s in solids), Area=24.0, BoundBox=bb, Faces=[face])


def test_a_compound_measures_by_its_solids():
    one = _compound([_solid(8.0, (1.0, 2.0, 3.0))])
    assert fingerprint.center_of_mass(one) == (1.0, 2.0, 3.0)  # one solid: its own center of mass
    two = _compound([_solid(8.0, (1.0, 1.0, 1.0)), _solid(24.0, (3.0, 1.0, 1.0))])
    assert fingerprint.center_of_mass(two) == (2.5, 1.0, 1.0)
    flipped = _compound([_solid(-8.0, (1.0, 1.0, 1.0)), _solid(24.0, (3.0, 1.0, 1.0))])
    assert fingerprint.center_of_mass(flipped) == (2.5, 1.0, 1.0)  # an inside-out solid weighs the same
    assert fingerprint.center_of_mass(_compound([_solid(-8.0, (1.0, 2.0, 3.0))])) == (1.0, 2.0, 3.0)
    assert fingerprint.center_of_mass(_compound([])) == (9.0, 9.0, 9.0)  # no solids: the box center
    measured = fingerprint.measure(two)
    assert measured["solids"] == 2 and measured["center_of_mass"] == [2.5, 1.0, 1.0]
    assert measured["faces"] == {"Plane": 1} and measured["bbox"] == [0.0, 0.0, 0.0, 4.0, 2.0, 2.0]

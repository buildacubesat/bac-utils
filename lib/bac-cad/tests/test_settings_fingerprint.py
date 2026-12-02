# SPDX-License-Identifier: MIT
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
    assert len(fingerprint.compare(PRINT, dict(PRINT, volume=9564.0, faces={"Plane": 170}))) == 2
    path = tmp_path / "rail.json"
    fingerprint.dump(path, {"1U-chamfer": PRINT})
    assert fingerprint.load(path) == {"1U-chamfer": PRINT}
    assert fingerprint.load(tmp_path / "none.json") == {}

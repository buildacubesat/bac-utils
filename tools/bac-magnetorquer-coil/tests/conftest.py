# SPDX-License-Identifier: MIT
from __future__ import annotations

import importlib.util

import pytest

# Until the workspace is synced with this tool in it, leave its tests out instead of failing the collection.
collect_ignore_glob = [] if importlib.util.find_spec("bac_magnetorquer_coil") else ["test_*.py"]


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """No developer config and a scratch working directory."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr("bac_common.config.CONFIG_DIR", tmp_path / "home" / ".config" / "bac")
    monkeypatch.chdir(tmp_path)

# SPDX-License-Identifier: MIT
"""The default board model: 23 MB, so it stays out of git and is downloaded once."""

from __future__ import annotations

import http.client
import os
import urllib.error
import urllib.request
from pathlib import Path

from bac_common.errors import BacError
from bac_common.utils import sha256_file

MODEL_NAME = "bac-sbc-cm5-carrier-board-v2r2.glb"
MODEL_URL = (
    f"https://codeberg.org/buildacubesat-project/bac-hardware/releases/download/sbc-cm5-carrier-board-v2r2/{MODEL_NAME}"
)
MODEL_SHA256 = "a057a24c666560c855823331324ab03c5e08b0ced4a0369366aa40cf88763474"


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME")
    return (Path(base) if base else Path.home() / ".cache") / "bac" / "bac-imu-view"


def cached_model() -> Path:
    return cache_dir() / MODEL_NAME


def download_model(url: str = MODEL_URL, sha256: str = MODEL_SHA256) -> Path:
    """Fetch the model into the cache. A partial or altered file is never kept."""
    target = cached_model()
    part = target.with_suffix(".part")
    hint = f"Pass a board model with --model, or save it as {target}."
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=30) as resp, part.open("wb") as out:
            while chunk := resp.read(1 << 20):
                out.write(chunk)
        if sha256_file(part) != sha256:
            raise BacError(f"The downloaded board model has the wrong checksum: {url}", hint)
        part.replace(target)
    except (OSError, http.client.HTTPException) as exc:
        reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
        raise BacError(f"Could not download the board model: {reason}", hint) from exc
    finally:
        part.unlink(missing_ok=True)
    return target

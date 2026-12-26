# SPDX-License-Identifier: MIT
"""Vary one or two parameters and collect the figures for each combination."""

from __future__ import annotations

import csv
import itertools
from pathlib import Path
from typing import Any

from .board import load_board
from .config import Config, parse_value
from .geometry import build_layout
from .model import evaluate


def parse_vary(spec: str) -> tuple[str, list[Any]]:
    """'coil.track_width=0.15:0.40:0.05' or 'coil.layers=2,4,6'."""
    if "=" not in spec:
        raise ValueError(f"'{spec}': expected key=start:stop:step or key=v1,v2,...")
    key, text = spec.split("=", 1)
    if ":" in text:
        parts = [float(p) for p in text.split(":")]
        if len(parts) != 3 or parts[2] <= 0:
            raise ValueError(f"'{spec}': a range is start:stop:step with step > 0")
        start, stop, step = parts
        count = int(round((stop - start) / step))
        values: list[Any] = [round(start + i * step, 9) for i in range(count + 1)]
    else:
        values = [parse_value(v) for v in text.split(",")]
    if not values:
        raise ValueError(f"'{spec}': no values")
    return key.strip(), values


def run(cfg: Config, varies: list[tuple[str, list[Any]]], progress=None) -> list[dict]:
    board = load_board(cfg.board.preset, cfg.board.file or None)
    rows = []
    keys = [k for k, _ in varies]
    for combo in itertools.product(*[v for _, v in varies]):
        case = cfg.with_overrides(dict(zip(keys, combo, strict=True)))
        res = evaluate(case, build_layout(case, board))
        row = dict(zip(keys, combo, strict=True))
        data = res.to_dict()
        row.update({k: float(v) if isinstance(v, float) else v for k, v in data.items() if k != "warnings"})
        row["warnings"] = len(res.warnings)
        rows.append(row)
        if progress:
            progress()
    return rows


def write_csv(rows: list[dict], out: str | Path) -> Path:
    out = Path(out)
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return out

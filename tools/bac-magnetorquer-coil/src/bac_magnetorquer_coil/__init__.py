# SPDX-License-Identifier: MIT
"""Explore PCB magnetorquer coil layouts on a BAC panel outline."""

from .board import Board, load_board
from .config import Config, config_from_dict, load_config
from .geometry import Layout, build_layout
from .model import Result, evaluate

__version__ = "0.2.0"
__all__ = [
    "Board",
    "Config",
    "Layout",
    "Result",
    "build_layout",
    "config_from_dict",
    "evaluate",
    "load_board",
    "load_config",
]

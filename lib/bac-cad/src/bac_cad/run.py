# SPDX-License-Identifier: MIT
"""Entry point guard for freecadcmd scripts: freecadcmd exits with code 0 even when the script raises."""

from __future__ import annotations

import os
import sys
import traceback

__all__ = ["guarded", "say"]


def say(*args):
    """print and flush (freecadcmd buffers stdout, and os._exit skips the flush); survives an ASCII console"""
    text = " ".join(str(a) for a in args)
    out = sys.__stdout__ or sys.stdout  # the real console, also when the FreeCAD GUI redirects sys.stdout
    enc = getattr(out, "encoding", None) or "ascii"
    out.write(text.encode(enc, errors="replace").decode(enc, errors="replace") + "\n")
    out.flush()


def guarded(main):
    """run main(); on any exception print it and exit with code 1, otherwise exit with code 0"""
    try:
        main()
    except Exception as ex:
        traceback.print_exc(file=sys.__stderr__ or sys.stderr)
        say(f"BUILD FAILED: {ex}")
        os._exit(1)
    for stream in (sys.stdout, sys.stderr, sys.__stdout__, sys.__stderr__):
        if stream is not None and hasattr(stream, "flush"):
            stream.flush()
    os._exit(0)

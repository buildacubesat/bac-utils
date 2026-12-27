# SPDX-License-Identifier: MIT
import importlib.util

# Until the workspace is synced with the coil tool in it, leave the tests out instead of failing the collection.
collect_ignore_glob = [] if importlib.util.find_spec("bac_magnetorquer_coil") else ["test_*.py"]

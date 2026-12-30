# SPDX-License-Identifier: MIT
"""GLB and glTF scenes, and what a KiCad board export needs on top.

A glTF scene is in meters with Y up and its material colors are linear RGB; it
is read node by node with each node's transform and comes out in millimeters
with Z up and sRGB colors, the frame and colors every other loader uses. The
file's own vertex normals are kept, so curved surfaces shade as the exporter
meant them. The reader is a plain one for what CAD exporters write: triangle
primitives with positions, optional normals and indices, one base color per
material. Textures, vertex colors, skins and compressed buffers are not read.

``kicad-cli pcb export glb`` names the board's own geometry: ``<board>_PCB``
(the body), ``_pad``, ``_silkscreen`` and ``_soldermask``. When a scene has
such a body it is a board, and four things change: the mask film is left out
(KiCad writes it as a thin translucent sheet, and on outlines with arcs as a
broken one), the body's top and bottom faces take the mask color instead, its
edge takes the FR4 laminate color (KiCad gives the whole body the mask color,
so a red board would show red edges), and the pads, which KiCad writes in a
neutral gray, take the color of the copper finish.
"""

from __future__ import annotations

import base64
import json
import re
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from bac_design_tokens.build import materials

from .mesh import SMOOTH_ANGLE_DEG, LoadError, Mesh, face_normals, hex_to_rgb, smooth_corner_normals

__all__ = [
    "FINISH_COLORS",
    "LAMINATE",
    "MASK_COLORS",
    "BoardColors",
    "finish_color",
    "load_gltf",
    "mask_color",
    "write_glb",
]

Rgb = tuple[float, float, float]

M_TO_MM = 1000.0
BODY_RE = re.compile(r"^(.+)_PCB(?:_\d+)?$")  # the body mesh name gives the board stem
ROLES = ("PCB", "pad", "silkscreen", "soldermask")
INDEX_TYPES = (5121, 5123, 5125)
FLAT_FACE_COS = 0.9  # a body face whose normal is this close to the board normal is top or bottom

MATERIALS = materials()  # the BAC material palette, Identity Guide §4.6

# Solder mask colors by KiCad's stackup names. Green is the palette's; the others are KiCad's own
# stackup colors.
MASK_COLORS = {
    "green": MATERIALS["board-mask-green"].color,
    "red": "#B51315",
    "blue": "#023BA2",
    "purple": "#200235",
    "black": "#0B0B0B",
    "white": "#F5F5F5",
    "yellow": "#C2C300",
}
DEFAULT_MASK = "green"

# Pad colors by copper finish. A finish not listed here is taken as tin.
GOLD, TIN, COPPER = (MATERIALS[name].color for name in ("gold", "tin", "copper"))
FINISH_COLORS = {
    "enig": GOLD,
    "enepig": GOLD,
    "hard gold": GOLD,
    "immersion gold": GOLD,
    "osp": COPPER,
    "ht_osp": COPPER,
    "none": COPPER,
}
DEFAULT_FINISH = "enig"

# The board edge: FR4 laminate, the light olive gray of a bare glass-epoxy edge. Every BAC board is FR4,
# so the edge does not follow the stackup's dielectric color (a prepreg named "Phenolic natural" would
# turn it red).
LAMINATE = MATERIALS["board-substrate"].color


def mask_color(text: str) -> Rgb:
    """A mask color from a stackup name (``Green``) or a hex value (``#RRGGBB``; an alpha pair is dropped)."""
    key = text.strip().lower()
    if key in MASK_COLORS:
        return hex_to_rgb(MASK_COLORS[key])
    value = text.strip().lstrip("#")
    if len(value) == 8:
        value = value[:6]
    try:
        return hex_to_rgb(value)
    except ValueError as e:
        names = ", ".join(MASK_COLORS)
        raise ValueError(f"mask color must be one of {names} or #RRGGBB, got {text!r}") from e


def finish_color(text: str) -> Rgb:
    """The pad color of a copper finish as the stackup names it (``ENIG``, ``HAL lead-free``, ``OSP``)."""
    return hex_to_rgb(FINISH_COLORS.get(text.strip().lower(), TIN))


@dataclass(frozen=True)
class BoardColors:
    """The colors a KiCad board export does not carry in a usable form."""

    mask: Rgb = mask_color(DEFAULT_MASK)
    finish: Rgb = finish_color(DEFAULT_FINISH)
    laminate: Rgb = hex_to_rgb(LAMINATE)


# --- container and accessors -------------------------------------------------

GLB_MAGIC, CHUNK_JSON, CHUNK_BIN = 0x46546C67, 0x4E4F534A, 0x004E4942
COMPONENT_DTYPES = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
TYPE_SIZES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
TRIANGLES = 4
# Y up → Z up: (x, y, z) → (x, -z, y)
TO_Z_UP = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]])


def _read_container(path: Path) -> tuple[dict, list[bytes]]:
    """The JSON document and its buffers, from a ``.glb`` or a ``.gltf`` with its files or data URIs."""
    raw = path.read_bytes()
    embedded: bytes | None = None
    if raw[:4] == b"glTF":
        if len(raw) < 20:
            raise LoadError(f"{path.name} is cut short.")
        offset, text = 12, None
        while offset + 8 <= len(raw):
            length, kind = struct.unpack_from("<II", raw, offset)
            chunk = raw[offset + 8 : offset + 8 + length]
            if kind == CHUNK_JSON:
                text = chunk
            elif kind == CHUNK_BIN and embedded is None:
                embedded = chunk
            offset += 8 + length
        if text is None:
            raise LoadError(f"{path.name} has no JSON chunk.")
        raw = text
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise LoadError(f"{path.name} is not a glTF file: {e}") from e
    if not isinstance(doc, dict):
        raise LoadError(f"{path.name} is not a glTF file.")
    required = doc.get("extensionsRequired") or []
    if required:
        raise LoadError(f"{path.name} needs glTF extensions this reader does not have: {', '.join(required)}.")
    buffers = []
    for i, buf in enumerate(doc.get("buffers", [])):
        uri = buf.get("uri")
        if uri is None:
            if embedded is None or i != 0:
                raise LoadError(f"{path.name}: buffer {i} has no data.")
            buffers.append(embedded)
        elif uri.startswith("data:"):
            buffers.append(base64.b64decode(uri.split(",", 1)[1]))
        else:
            try:
                buffers.append((path.parent / uri).read_bytes())
            except OSError as e:
                raise LoadError(f"{path.name}: buffer file {uri} could not be read.") from e
    return doc, buffers


def _accessor(doc: dict, buffers: list[bytes], index: int) -> np.ndarray:
    """An accessor as a ``(count, components)`` array, or ``(count,)`` for scalars. A view, not a copy."""
    acc = doc["accessors"][index]
    dtype = np.dtype(COMPONENT_DTYPES[acc["componentType"]])
    size = TYPE_SIZES[acc["type"]]
    count = acc["count"]
    if "bufferView" not in acc:
        out = np.zeros((count, size), dtype)
    else:
        view = doc["bufferViews"][acc["bufferView"]]
        start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
        stride = view.get("byteStride") or dtype.itemsize * size
        if stride < dtype.itemsize * size:
            raise ValueError(f"accessor {index}: byteStride {stride} is smaller than its element")
        out = np.ndarray((count, size), dtype, buffers[view["buffer"]], start, (stride, dtype.itemsize))
    return out[:, 0] if size == 1 else out


def linear_to_srgb(rgb) -> Rgb:
    """glTF base colors are linear; every color in a :class:`~.mesh.Mesh` is sRGB."""
    c = np.clip(np.asarray(rgb, np.float64)[:3], 0.0, 1.0)
    out = np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)
    return (float(out[0]), float(out[1]), float(out[2]))


def _node_matrix(node: dict) -> np.ndarray:
    if "matrix" in node:
        return np.asarray(node["matrix"], np.float64).reshape(4, 4).T  # stored column by column
    m = np.eye(4)
    q = np.asarray(node.get("rotation", (0.0, 0.0, 0.0, 1.0)), np.float64)
    x, y, z, w = q / (np.linalg.norm(q) or 1.0)
    m[:3, :3] = [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]
    m[:3, :3] *= np.asarray(node.get("scale", (1.0, 1.0, 1.0)), np.float64)[None, :]
    m[:3, 3] = node.get("translation", (0.0, 0.0, 0.0))
    return m


def _instances(doc: dict) -> list[tuple[int, np.ndarray]]:
    """Every (mesh index, world matrix) of the default scene, in document order."""
    nodes = doc.get("nodes", [])
    scenes = doc.get("scenes", [])
    if scenes:
        roots = scenes[min(doc.get("scene", 0), len(scenes) - 1)].get("nodes", [])
    else:
        children = {c for n in nodes for c in n.get("children", [])}
        roots = [i for i in range(len(nodes)) if i not in children]
    out = []
    seen: set[int] = set()
    stack = [(i, np.eye(4)) for i in reversed(roots)]
    while stack:
        index, parent = stack.pop()
        if not 0 <= index < len(nodes):
            continue
        if index in seen:  # a glTF node hierarchy is a strict tree
            raise ValueError(f"node {index} is used twice")
        seen.add(index)
        node = nodes[index]
        world = parent @ _node_matrix(node)
        if not np.isfinite(world).all():
            raise ValueError(f"node {index} has a transform that is not finite")
        if "mesh" in node:
            out.append((node["mesh"], world))
        stack.extend((c, world) for c in reversed(node.get("children", [])))
    return out


def _mesh_parts(doc: dict, buffers: list[bytes], mesh: dict, colors: list[Rgb | None], default: Rgb):
    """One mesh's triangle primitives joined: vertices (file frame), faces, corner normals or ``None`` per
    primitive range, face colors. ``None`` when it has no triangles."""
    vs, fs, ns, cs = [], [], [], []
    offset = 0
    colored = False
    for prim in mesh.get("primitives", []):
        if prim.get("mode", TRIANGLES) != TRIANGLES or "POSITION" not in prim.get("attributes", {}):
            continue
        v = np.asarray(_accessor(doc, buffers, prim["attributes"]["POSITION"]), np.float64)
        if "indices" in prim:
            if doc["accessors"][prim["indices"]]["componentType"] not in INDEX_TYPES:
                raise ValueError("indices must be unsigned integers")
            idx = np.asarray(_accessor(doc, buffers, prim["indices"]), np.int64)
        else:
            idx = np.arange(v.shape[0], dtype=np.int64)
        f = idx[: idx.size // 3 * 3].reshape(-1, 3)
        if f.shape[0] == 0:
            continue
        if "NORMAL" in prim["attributes"]:
            vn = np.asarray(_accessor(doc, buffers, prim["attributes"]["NORMAL"]), np.float32)
            n = vn[f]
        else:
            n = smooth_corner_normals(v, f, SMOOTH_ANGLE_DEG)
        material = prim.get("material")
        color = colors[material] if material is not None and 0 <= material < len(colors) else None
        colored = colored or color is not None
        vs.append(v)
        fs.append(f + offset)
        ns.append(n)
        cs.append(np.tile(np.asarray(color or default, np.float32), (f.shape[0], 1)))
        offset += v.shape[0]
    if not fs:
        return None
    return np.vstack(vs), np.vstack(fs), np.vstack(ns), np.vstack(cs), colored


def _roles(meshes: list) -> list[str]:
    """Each mesh's part in a KiCad board export; "" for a component model or when the file is no board.

    The body mesh name (``<stem>_PCB``) gives the stem, and only ``<stem>_<role>`` names count, so a
    model's own mesh that happens to end in ``_pad`` stays a model."""
    names = [m.get("name") if isinstance(m.get("name"), str) else "" for m in meshes]
    stems = {found.group(1) for name in names if (found := BODY_RE.match(name))}
    roles = []
    for name in names:
        role = ""
        for stem in stems:
            found = re.fullmatch(re.escape(stem) + r"_([A-Za-z]+)(?:_\d+)?", name)
            if found and found.group(1) in ROLES:
                role = found.group(1)
        roles.append(role)
    return roles


def load_gltf(path: Path, default_color: Rgb, board: BoardColors | None = None) -> Mesh:
    """Read a GLB or glTF file. ``board`` gives the mask and finish colors of a KiCad board export."""
    try:
        return _load(path, default_color, board)
    except OSError as e:
        raise LoadError(f"Could not read {path.name}: {e}") from e
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, struct.error) as e:
        raise LoadError(f"{path.name} is not a glTF file this reader understands: {type(e).__name__}: {e}") from e


def _load(path: Path, default_color: Rgb, board: BoardColors | None) -> Mesh:
    doc, buffers = _read_container(path)
    meshes = doc.get("meshes", [])
    roles = _roles(meshes)
    is_board = "PCB" in roles
    board_colors = (board or BoardColors()) if is_board else None
    # Model colors come from STEP through OCCT and are linear, as glTF wants. KiCad writes its own
    # board colors (silkscreen, pads, body) as sRGB values, so those meshes take them as they are.
    colors: list[Rgb | None] = []
    board_srgb: list[Rgb | None] = []
    for material in doc.get("materials", []):
        pbr = material.get("pbrMetallicRoughness") or {}
        factor = pbr.get("baseColorFactor", (1.0, 1.0, 1.0, 1.0))
        colors.append(linear_to_srgb(factor))
        board_srgb.append(tuple(float(x) for x in np.clip(np.asarray(factor, np.float64)[:3], 0.0, 1.0)))

    cache: dict[int, tuple | None] = {}
    all_v, all_f, all_n, all_c = [], [], [], []
    offset = 0
    colored = False
    for index, world in _instances(doc):
        if not 0 <= index < len(meshes):
            continue
        role = roles[index]
        if role == "soldermask":
            continue
        if index not in cache:
            cache[index] = _mesh_parts(doc, buffers, meshes[index], board_srgb if role else colors, default_color)
        part = cache[index]
        if part is None:
            continue
        v, f, n, c, has_color = part
        rotation = TO_Z_UP @ world[:3, :3]
        v = (v @ rotation.T + TO_Z_UP @ world[:3, 3]) * M_TO_MM
        n = n.reshape(-1, 3).astype(np.float64) @ np.linalg.inv(rotation)  # the inverse transpose, on rows
        length = np.linalg.norm(n, axis=1)
        bad = (length < 1e-12).reshape(-1, 3)
        n = (n / np.where(length < 1e-12, 1.0, length)[:, None]).astype(np.float32).reshape(-1, 3, 3)
        if np.linalg.det(rotation) < 0:  # a mirroring node turns the winding over
            f = f[:, ::-1]
            n = n[:, ::-1, :]
            bad = bad[:, ::-1]
        flat = face_normals(v, f)
        if bad.any():  # a corner without a usable normal takes its face's
            n[bad] = np.repeat(flat[:, None, :], 3, axis=1)[bad]
        if role == "pad":
            c = np.tile(np.asarray(board_colors.finish, np.float32), (f.shape[0], 1))
        elif role == "PCB":
            top_or_bottom = np.abs(flat[:, 2]) > FLAT_FACE_COS
            c = np.where(top_or_bottom[:, None], board_colors.mask, board_colors.laminate).astype(np.float32)
        colored = colored or has_color
        all_v.append(v)
        all_f.append(f + offset)
        all_n.append(n)
        all_c.append(c)
        offset += v.shape[0]
    if not all_f:
        raise LoadError(f"{path.name} contains no triangles.")
    asset = doc.get("asset") or {}
    generator = str((asset.get("extras") or {}).get("generator", "") or asset.get("generator", ""))
    stats = {
        "format": path.suffix.lower().lstrip("."),
        "colored": colored or is_board,
        "units": "m",
        "board": is_board,
        "parts": len(all_f),
        "generator": generator,
    }
    return Mesh(np.vstack(all_v), np.vstack(all_f), np.vstack(all_n), np.vstack(all_c), stats)


def write_glb(path: Path, parts: list[tuple]) -> None:
    """Write named triangle meshes as a binary glTF: ``(name, vertices, faces, color)`` each, with vertex
    normals as an optional fifth item. Vertices are in meters with Y up, the color is linear RGB.

    The smallest valid file: one node per mesh, positions and 32-bit indices, one material per mesh. The
    tests make their boards with it."""
    blob = bytearray()
    doc: dict = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": []}], "buffers": [{}]}
    for key in ("nodes", "meshes", "materials", "accessors", "bufferViews"):
        doc[key] = []

    def accessor(data: np.ndarray, target: int, component: int, kind: str, bounds: bool = False) -> int:
        view = {"buffer": 0, "byteOffset": len(blob), "byteLength": data.nbytes, "target": target}
        doc["bufferViews"].append(view)
        blob.extend(data.tobytes())
        entry = {"bufferView": len(doc["bufferViews"]) - 1, "componentType": component, "type": kind}
        entry["count"] = int(data.shape[0])
        if bounds:
            entry["min"], entry["max"] = data.min(axis=0).tolist(), data.max(axis=0).tolist()
        doc["accessors"].append(entry)
        return len(doc["accessors"]) - 1

    for i, (name, vertices, faces, color, *rest) in enumerate(parts):
        positions = np.ascontiguousarray(vertices, "<f4")
        attributes = {"POSITION": accessor(positions, 34962, 5126, "VEC3", bounds=True)}
        if rest:
            attributes["NORMAL"] = accessor(np.ascontiguousarray(rest[0], "<f4"), 34962, 5126, "VEC3")
        indices = accessor(np.ascontiguousarray(faces, "<u4").reshape(-1), 34963, 5125, "SCALAR")
        doc["materials"].append({"pbrMetallicRoughness": {"baseColorFactor": [*map(float, color), 1.0]}})
        primitive = {"attributes": attributes, "indices": indices, "material": i}
        doc["meshes"].append({"name": name, "primitives": [primitive]})
        doc["nodes"].append({"mesh": i, "name": name})
        doc["scenes"][0]["nodes"].append(i)
    doc["buffers"][0]["byteLength"] = len(blob)
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    blob += b"\0" * (-len(blob) % 4)
    total = 12 + 8 + len(text) + 8 + len(blob)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as out:
        out.write(struct.pack("<III", GLB_MAGIC, 2, total))
        out.write(struct.pack("<II", len(text), CHUNK_JSON) + text)
        out.write(struct.pack("<II", len(blob), CHUNK_BIN) + bytes(blob))

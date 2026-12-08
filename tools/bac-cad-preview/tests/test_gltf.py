# SPDX-License-Identifier: MIT
from __future__ import annotations

import json
import struct

import numpy as np
import pytest
import trimesh
from bac_cad_preview import cli
from bac_cad_preview.camera import view_rotation
from bac_cad_preview.gltf import (
    LAMINATE,
    BoardColors,
    _instances,
    _node_matrix,
    finish_color,
    linear_to_srgb,
    load_gltf,
    mask_color,
    write_glb,
)
from bac_cad_preview.mesh import LoadError, hex_to_rgb, load
from bac_cad_preview.preview import make_preview
from PIL import Image

from bac_common.testing import invoke

FR4 = (0.15, 0.17, 0.07)  # linear, as an exporter writes it
GRAY = (0.6, 0.6, 0.6)


def _key(color) -> tuple[float, ...]:
    return tuple(round(float(c), 3) for c in color)


def _box(extents, center=(0.0, 0.0, 0.0)):
    """A box in the glTF frame: meters, Y up."""
    m = trimesh.creation.box(extents=extents)
    return np.asarray(m.vertices) + np.asarray(center), np.asarray(m.faces)


def _board(path, stem="demo"):
    """A 20 × 10 mm board 1.6 mm thick as kicad-cli names it, with a pad, silkscreen, the mask film and a part."""
    t = 0.0016
    write_glb(
        path,
        [
            (f"{stem}_PCB", *_box((0.020, t, 0.010)), FR4),
            (f"{stem}_pad", *_box((0.002, 0.00004, 0.002), (0.005, t / 2 + 0.00002, 0)), (0.2, 0.2, 0.2)),
            (f"{stem}_silkscreen", *_box((0.004, 0.00002, 0.001), (-0.005, t / 2 + 0.00001, 0)), (0.9, 0.9, 0.9)),
            (f"{stem}_soldermask", *_box((0.020, 0.00001, 0.010), (0, t / 2 + 0.000005, 0)), (0.0, 0.1, 0.0)),
            ("SOIC-8", *_box((0.005, 0.0015, 0.004), (0, t / 2 + 0.00075, 0)), (0.0, 0.0, 0.0)),
        ],
    )
    return path


def test_a_scene_comes_out_in_mm_with_z_up_and_srgb_colors(tmp_path):
    p = tmp_path / "part.glb"
    write_glb(p, [("part", *_box((0.040, 0.003, 0.025)), (0.5, 0.2, 0.0))])
    m = load(p, GRAY)
    np.testing.assert_allclose(m.size_mm(), [40, 25, 3], atol=1e-4)  # Y up became Z up
    assert m.n_triangles == 12 and m.stats["colored"] and not m.stats["board"]
    np.testing.assert_allclose(m.colors[0], linear_to_srgb((0.5, 0.2, 0.0)), atol=1e-6)
    assert m.colors[0][0] == pytest.approx(0.7354, abs=1e-3)  # linear 0.5 is sRGB 0.735
    # the normals point out of the box
    centers = m.vertices[m.faces].mean(axis=1)
    assert (np.einsum("ij,ij->i", m.normals[:, 0, :], centers) > 0).all()


def test_a_kicad_board_gets_its_mask_and_finish_and_loses_the_film(tmp_path):
    m = load_gltf(_board(tmp_path / "b.glb"), GRAY, BoardColors(mask=mask_color("blue"), finish=finish_color("ENIG")))
    assert m.stats["board"] and m.n_triangles == 4 * 12  # five boxes written, the mask film left out
    colors = {_key(c) for c in m.colors}
    blue, gold, edge = _key(mask_color("blue")), _key(hex_to_rgb("#C9A55A")), _key(hex_to_rgb(LAMINATE))
    assert {blue, gold, edge} <= colors and _key(linear_to_srgb(FR4)) not in colors
    body = m.faces[:12]
    normals_z = np.abs(np.cross(*(m.vertices[body[:, i]] - m.vertices[body[:, 0]] for i in (1, 2)))[:, 2])
    flat = normals_z > 1e-9  # the top and bottom faces
    assert flat.sum() == 4
    assert all(_key(c) == blue for c in m.colors[:12][flat])
    assert all(_key(c) == edge for c in m.colors[:12][~flat])


def test_kicad_board_colors_are_srgb_and_model_colors_linear(tmp_path):
    # KiCad writes black silkscreen as 0.08 and keeps it; a model's 0.0192 (OCCT, linear) is KiCad's 0.148.
    p = tmp_path / "silk.glb"
    t = 0.0016
    write_glb(
        p,
        [
            ("silk_PCB", *_box((0.020, t, 0.010)), FR4),
            ("silk_silkscreen", *_box((0.004, 0.00002, 0.001), (-0.005, t / 2 + 0.00001, 0)), (0.08, 0.08, 0.08)),
            ("IC", *_box((0.005, 0.0015, 0.004), (0, t / 2 + 0.00075, 0)), (0.0192, 0.0185, 0.0185)),
        ],
    )
    m = load(p, GRAY)
    colors = {_key(c) for c in m.colors}
    assert _key((0.08, 0.08, 0.08)) in colors
    assert _key(linear_to_srgb((0.0192, 0.0185, 0.0185))) in colors
    assert linear_to_srgb((0.0192, 0.0185, 0.0185))[0] == pytest.approx(0.148, abs=1e-3)


def test_the_board_edge_is_fr4_whatever_color_the_export_gives_the_body(tmp_path):
    p = tmp_path / "red.glb"
    t = 0.0016
    write_glb(p, [("red_PCB", *_box((0.020, t, 0.010)), (0.47, 0.0, 0.0))])  # KiCad's body in the red mask
    m = load_gltf(p, GRAY, BoardColors(mask=mask_color("red"), laminate=hex_to_rgb("#102030")))
    assert {_key(c) for c in m.colors} == {_key(mask_color("red")), _key(hex_to_rgb("#102030"))}
    assert BoardColors().laminate == hex_to_rgb(LAMINATE) == hex_to_rgb("#AEB493")


def test_the_board_defaults_are_bac_green_and_gold(tmp_path):
    m = load(_board(tmp_path / "b.glb"), GRAY)
    assert {_key(mask_color("green")), _key(hex_to_rgb("#C9A55A"))} <= {_key(c) for c in m.colors}
    assert mask_color("Green") == hex_to_rgb("#1F5C3A") == BoardColors().mask


def test_mask_and_finish_colors():
    assert mask_color("#102030") == mask_color("102030FF") == hex_to_rgb("#102030")
    assert mask_color(" Black ") == hex_to_rgb("#0B0B0B")
    with pytest.raises(ValueError, match="green, red"):
        mask_color("teal")
    assert finish_color("ENIG") == finish_color("Immersion gold") == hex_to_rgb("#C9A55A")
    assert finish_color("HAL lead-free") == finish_color("something new") == hex_to_rgb("#C4C6C8")
    assert finish_color("OSP") == hex_to_rgb("#B87333")


def test_nodes_place_and_repeat_a_mesh():
    quarter_turn_y = [0.0, 2**-0.5, 0.0, 2**-0.5]
    doc = {
        "scenes": [{"nodes": [0]}],
        "nodes": [
            {"children": [1, 2], "translation": [1.0, 0.0, 0.0]},
            {"mesh": 0, "translation": [0.0, 2.0, 0.0]},
            {"mesh": 0, "rotation": quarter_turn_y, "scale": [2.0, 1.0, 1.0]},
        ],
    }
    found = _instances(doc)
    assert [i for i, _ in found] == [0, 0]
    np.testing.assert_allclose(found[0][1][:3, 3], [1.0, 2.0, 0.0])
    np.testing.assert_allclose(found[1][1] @ [1.0, 0.0, 0.0, 1.0], [1.0, 0.0, -2.0, 1.0], atol=1e-12)
    column_major = list(range(16))
    assert _node_matrix({"matrix": column_major})[0, 3] == 12


def test_two_instances_of_one_mesh_are_both_loaded(tmp_path):
    p = tmp_path / "two.glb"
    write_glb(p, [("part", *_box((0.01, 0.01, 0.01)), GRAY)])
    raw = p.read_bytes()
    n = struct.unpack_from("<I", raw, 12)[0]
    doc = json.loads(raw[20 : 20 + n])
    doc["nodes"].append({"mesh": 0, "translation": [0.05, 0.0, 0.0]})
    doc["scenes"][0]["nodes"].append(1)
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    rest = raw[20 + n :]
    p.write_bytes(
        struct.pack("<III", 0x46546C67, 2, 20 + len(text) + len(rest))
        + struct.pack("<II", len(text), 0x4E4F534A)
        + text
        + rest
    )
    m = load(p, GRAY)
    assert m.n_triangles == 24
    np.testing.assert_allclose(m.size_mm(), [60, 10, 10], atol=1e-4)


def test_unreadable_files_are_load_errors(tmp_path):
    cut = tmp_path / "cut.glb"
    cut.write_bytes(b"glTF\x02\x00\x00\x00")
    with pytest.raises(LoadError, match="cut short"):
        load(cut, GRAY)
    draco = tmp_path / "draco.gltf"
    draco.write_text(json.dumps({"asset": {"version": "2.0"}, "extensionsRequired": ["KHR_draco_mesh_compression"]}))
    with pytest.raises(LoadError, match="KHR_draco_mesh_compression"):
        load(draco, GRAY)
    empty = tmp_path / "empty.gltf"
    empty.write_text(json.dumps({"asset": {"version": "2.0"}}))
    with pytest.raises(LoadError, match="no triangles"):
        load(empty, GRAY)
    broken = tmp_path / "broken.gltf"
    broken.write_text(
        json.dumps(
            {
                "scenes": [{"nodes": [0]}],
                "nodes": [{"mesh": 0}],
                "meshes": [{"primitives": [{"attributes": {"POSITION": 3}}]}],
            }
        )
    )
    with pytest.raises(LoadError, match="not a glTF file this reader understands"):
        load(broken, GRAY)


def test_a_board_preview_keeps_shading_on_a_black_part(tmp_path):
    board = load(_board(tmp_path / "b.glb"), GRAY)
    preview = make_preview(board, view_rotation((0.0, 0.0, 0.0), "zp"), gizmo=False)
    assert preview.image.size == (720, 720) and preview.unit_mm is None
    r, g, b, a = preview.image.getpixel((360, 360))  # the black part in the middle of the board
    assert a == 255 and 10 <= r == g == b <= 40


def test_cli_renders_a_board_glb_in_the_board_view(tmp_path):
    src = _board(tmp_path / "bac-demo.glb")
    r = invoke(cli._main, ["--mask-color", "black", str(src)])
    assert r.exit_code == 0, r.output
    assert "KiCad board, mask black" in r.stdout.replace("\n", " ") and "face zp auto" in r.stdout.replace("\n", " ")
    with Image.open(tmp_path / "bac-demo.webp") as im:
        assert im.size == (720, 720)
    bad = invoke(cli._main, ["--mask-color", "teal", str(src)])
    assert bad.exit_code == 2 and "mask color must be one of" in bad.output


def _gltf(tmp_path, nodes, normals, name="part"):
    """A one-triangle .gltf with a BOM, a data-URI buffer, interleaved positions and normals (byteStride 24)."""
    import base64

    positions = np.array([[0, 0, 0], [0.01, 0, 0], [0, 0, 0.01]], "<f4")
    data = np.hstack([positions, np.asarray(normals, "<f4")]).tobytes() + np.array([0, 1, 2], "<u2").tobytes()
    doc = {
        "asset": {"version": "2.0"},
        "scenes": [{"nodes": [0]}],
        "nodes": nodes,
        "meshes": [{"name": name, "primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": 2}]}],
        "buffers": [{"uri": "data:application/octet-stream;base64," + base64.b64encode(data).decode()}],
        "bufferViews": [
            {"buffer": 0, "byteLength": 72, "byteStride": 24},
            {"buffer": 0, "byteOffset": 72, "byteLength": 6},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"},
            {"bufferView": 0, "byteOffset": 12, "componentType": 5126, "count": 3, "type": "VEC3"},
            {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"},
        ],
    }
    p = tmp_path / "t.gltf"
    p.write_text("\ufeff" + json.dumps(doc), encoding="utf-8")
    return p


def _winding_normal(m):
    v, f = m.vertices, m.faces
    g = np.cross(v[f[0, 1]] - v[f[0, 0]], v[f[0, 2]] - v[f[0, 0]])
    return g / np.linalg.norm(g)


def test_file_normals_follow_rotation_mirror_and_missing_values(tmp_path):
    down = [[0, -1, 0]] * 3
    plain = load(_gltf(tmp_path, [{"mesh": 0}], down), GRAY)
    np.testing.assert_allclose(plain.normals[0], [[0, 0, -1]] * 3, atol=1e-6)  # -Y in the file is -Z here
    np.testing.assert_allclose(plain.size_mm(), [10, 10, 0], atol=1e-4)
    # a quarter turn about X (a quaternion that is not unit length) takes -Y to -Z in the file, +Y here
    turned = load(_gltf(tmp_path, [{"mesh": 0, "rotation": [1.0, 0.0, 0.0, 1.0]}], down), GRAY)
    np.testing.assert_allclose(turned.normals[0], [[0, 1, 0]] * 3, atol=1e-6)
    # mirrored and stretched: the winding turns over with the normals, which keep their direction
    mirrored = load(_gltf(tmp_path, [{"mesh": 0, "scale": [-1.0, 3.0, 1.0]}], down), GRAY)
    np.testing.assert_allclose(mirrored.normals[0], [[0, 0, -1]] * 3, atol=1e-6)
    assert _winding_normal(mirrored)[2] < 0
    # zero normals fall back to the face's own, also under the mirror
    for nodes in ([{"mesh": 0}], [{"mesh": 0, "scale": [-1.0, 1.0, 1.0]}]):
        m = load(_gltf(tmp_path, nodes, [[0, 0, 0]] * 3), GRAY)
        np.testing.assert_allclose(m.normals[0], [_winding_normal(m)] * 3, atol=1e-6)


def test_only_the_boards_own_names_are_board_parts(tmp_path):
    p = tmp_path / "b.glb"
    box = _box((0.01, 0.001, 0.01))
    red = (1.0, 0.0, 0.0)
    write_glb(
        p, [("demo_PCB_1", *box, FR4), ("demo_pad", *box, GRAY), ("LED_pad", *box, red), ("x_soldermask", *box, GRAY)]
    )
    m = load(p, GRAY)
    assert m.stats["board"] and m.n_triangles == 48  # a stranger's _soldermask stays, as a model
    keys = {_key(c) for c in m.colors}
    assert _key(linear_to_srgb(red)) in keys and _key(hex_to_rgb("#C9A55A")) in keys
    write_glb(p, [("Antenna_pad", *box, GRAY)])
    assert not load(p, GRAY).stats["board"]


def test_file_normals_written_by_write_glb_are_used(tmp_path):
    v, f = _box((0.01, 0.01, 0.01))
    up = np.tile([0.0, 1.0, 0.0], (v.shape[0], 1))
    p = tmp_path / "n.glb"
    write_glb(p, [("part", v, f, GRAY, up)])
    np.testing.assert_allclose(load(p, GRAY).normals.reshape(-1, 3), [[0, 0, 1]] * 36, atol=1e-6)


@pytest.mark.parametrize(
    "doc",
    [
        {"scenes": [{"nodes": [0]}], "nodes": [{"children": [0, 0]}]},
        {"meshes": 3},
        {"materials": [{"pbrMetallicRoughness": {"baseColorFactor": "red"}}]},
        {"materials": [{"pbrMetallicRoughness": None}], "meshes": [{"name": 5}]},
        {"scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "scale": [float("nan"), 1, 1]}], "meshes": [{}]},
        {"extensionsRequired": 5},
        {"buffers": [{"uri": "data:nocomma"}]},
    ],
)
def test_malformed_scenes_are_load_errors(tmp_path, doc):
    p = tmp_path / "bad.gltf"
    p.write_text(json.dumps(doc))
    with pytest.raises(LoadError):
        load(p, GRAY)


def test_signed_indices_and_short_strides_are_refused(tmp_path):
    p = _gltf(tmp_path, [{"mesh": 0}], [[0, -1, 0]] * 3)
    doc = json.loads(p.read_text(encoding="utf-8-sig"))
    doc["accessors"][2]["componentType"] = 5122
    p.write_text(json.dumps(doc))
    with pytest.raises(LoadError, match="unsigned"):
        load(p, GRAY)
    doc["accessors"][2]["componentType"] = 5123
    doc["bufferViews"][0]["byteStride"] = 8
    p.write_text(json.dumps(doc))
    with pytest.raises(LoadError, match="byteStride"):
        load(p, GRAY)

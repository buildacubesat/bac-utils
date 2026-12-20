# SPDX-License-Identifier: MIT
"""The extension inside Blender's Python (the ``bpy`` module): registration, the three tools' work on a sequencer.

Skipped where ``bpy`` is not importable. What stays untested here is
Blender's event plumbing – the modal timer ticks, the confirm dialogs, the
panels drawing – which needs a window.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest
from vse_testkit import EXTENSION_DIR, add_movies, sequencer_override, strips_of, top_level

pytest.importorskip("bpy")


# -- registration ---------------------------------------------------------------


def test_registration(bpy, extension, scene):
    assert hasattr(bpy.types, "SEQUENCER_OT_bac_bulk_import")
    assert hasattr(bpy.types, "SEQUENCER_OT_bac_sequential_proxies")
    assert hasattr(bpy.types, "SEQUENCER_OT_bac_separate_meta_preserve_trim")
    for panel in ("BAC_PT_vse_bulk_import", "BAC_PT_vse_sequential_proxies", "BAC_PT_vse_strip_utilities"):
        cls = getattr(bpy.types, panel)
        assert cls.bl_category == "VSE Tools" and cls.bl_space_type == "SEQUENCE_EDITOR"
    settings = scene.bac_vse_tools
    assert settings.pause_seconds == pytest.approx(0.1)
    assert settings.retries_per_file == 2 and settings.min_length == pytest.approx(5.0)
    assert settings.autosave is False and settings.autosave_dir == ""
    assert settings.proxy_scope == "CURRENT" and settings.proxy_size == "25" and settings.skip_existing is True
    assert settings.timeout_seconds == 180
    wm = bpy.context.window_manager
    assert hasattr(wm, "bac_vse_bulk_status") and hasattr(wm, "bac_vse_proxy_status")
    for name, prop in settings.bl_rna.properties.items():
        if name in ("rna_type", "name"):
            continue
        assert prop.description and not prop.description.endswith("."), f"{name}: {prop.description!r}"
        assert prop.name == prop.name.strip() and prop.name[0].isupper(), f"{name} display name {prop.name!r}"
    for name in ("stable_time", "check_interval", "timeout_seconds", "pause_seconds", "min_length"):
        assert settings.bl_rna.properties[name].name.endswith("(s)"), name


def test_manifest_matches_the_package():
    import tomllib

    manifest = tomllib.loads((EXTENSION_DIR / "blender_manifest.toml").read_text(encoding="utf-8"))
    assert manifest["id"] == "bac_vse_tools" == EXTENSION_DIR.name
    assert manifest["type"] == "add-on" and manifest["license"] == ["SPDX:MIT"]
    assert manifest["blender_version_min"] == "4.2.0"
    assert len(manifest["tagline"]) <= 64 and not manifest["tagline"].endswith(".")
    assert "files" in manifest["permissions"]
    assert "bl_info =" not in (EXTENSION_DIR / "__init__.py").read_text(encoding="utf-8")


def test_strips_api_fallback_for_blender_42(extension):
    """4.2 and 4.3 have only the ``sequences`` names; the helpers must not touch ``strips`` there."""
    from bac_vse_tools import _common

    class OldSeqed:
        sequences = ["top"]
        sequences_all = ["top", "inner"]

    class OldMeta:
        sequences = ["inner"]

    assert _common.strips(OldSeqed()) == ["top"]
    assert _common.all_strips(OldSeqed()) == ["top", "inner"]
    assert _common.children(OldMeta()) == ["inner"]


# -- bulk import ----------------------------------------------------------------


def run_import(bpy, scene, files, **options):
    from bac_vse_tools.bulk_import import BulkImportRun

    defaults = {"min_length": 0, "retries": 0, "match_fps": True, "autosave_dir": None}
    defaults.update(options)
    run = BulkImportRun(scene, list(files), **defaults)
    results = []
    with sequencer_override(bpy, scene):
        while not run.done:
            results.append(run.step())
    return run, results


def test_bulk_import_sequential_with_filter_and_fps(bpy, extension, scene, clips: Path):
    from bac_vse_tools._logic import list_media

    scene.render.fps = 30
    run, results = run_import(bpy, scene, list_media(clips), min_length=2.5, retries=1)
    assert run.total == 6
    kinds = [k for k, _ in results]
    # clip1, clip2, clip3, clip30, silent, voice
    assert kinds == ["short", "imported", "imported", "imported", "short", "imported"]
    assert (run.imported, run.skipped, run.failed) == (4, 2, 0)
    assert (scene.render.fps, scene.render.fps_base) == (25, 1.0)  # from clip1, even though it was dropped
    assert run.fps_changed == (25, 1.0)

    strips = sorted(strips_of(scene), key=lambda s: (s.frame_final_start, s.channel))
    # Blender's Add Movie names strips after the file, puts the sound on the given channel and the movie above it.
    assert [(s.name.split(".")[0], s.type, s.channel) for s in strips] == [
        ("clip2", "SOUND", 1),
        ("clip2", "MOVIE", 2),
        ("clip3", "SOUND", 1),
        ("clip3", "MOVIE", 2),
        ("clip30", "SOUND", 1),
        ("clip30", "MOVIE", 2),
        ("voice", "SOUND", 1),
    ]
    movies = [s for s in strips if s.type == "MOVIE"]
    sounds = [s for s in strips if s.type == "SOUND"]
    assert movies[0].frame_final_start == 1 and movies[0].frame_final_duration == 100
    assert sounds[0].frame_final_duration == movies[0].frame_final_duration  # in sync at 25 fps
    assert movies[1].frame_final_start == movies[0].frame_final_end + 1
    assert movies[2].frame_final_start == movies[1].frame_final_end + 1
    # the 30 fps clip in the 25 fps scene is retimed, not stretched: 4 s stays 4 s for picture and sound
    assert 99 <= movies[2].frame_final_duration <= 100
    assert sounds[2].frame_final_duration == movies[2].frame_final_duration
    voice = strips[-1]
    assert voice.frame_final_start == movies[2].frame_final_end + 1
    assert 74 <= voice.frame_final_duration <= 76
    assert run.summary() == "Finished: 4 imported, 2 too short, 0 failed"


def test_bulk_import_silent_clip_gets_no_sound_strip_and_keeps_color_management(bpy, extension, scene, clips):
    view_transform = scene.view_settings.view_transform
    run, results = run_import(bpy, scene, [clips / "silent.mp4"], match_fps=False)
    assert results == [("imported", "24 frames at 1")]  # a 1 s clip at 25 fps, retimed to the 24 fps scene
    assert [s.type for s in strips_of(scene)] == ["MOVIE"]
    assert scene.render.fps == 24  # match_fps off
    assert scene.view_settings.view_transform == view_transform  # set_view_transform=False


def test_bulk_import_appends_after_the_top_level_end(bpy, extension, scene, clips: Path):
    """A strip inside a trimmed meta may run past the meta's end; the next clip starts after the meta, not after it."""
    movies = add_movies(scene, clips, ("clip2", "clip3"))  # 1–101, 102–252
    for s in strips_of(scene):
        s.select = s in movies
    with sequencer_override(bpy, scene):
        bpy.ops.sequencer.meta_make()
    meta = next(s for s in strips_of(scene) if s.type == "META")
    meta.frame_final_end = 150
    run, _ = run_import(bpy, scene, [clips / "clip1.mp4"])
    new_movie = [s for s in strips_of(scene) if s.type == "MOVIE" and s.name.startswith("clip1")][0]
    assert new_movie.frame_final_start == 151
    assert scene.render.fps == 24  # the sequencer was not empty: fps untouched


def test_bulk_import_broken_file_is_failed_after_retries(bpy, extension, scene, tmp_path: Path, capsys):
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"not a movie")
    run, results = run_import(bpy, scene, [broken], retries=2)
    kind, note = results[0]
    assert kind == "failed" and "could not be loaded" in note
    assert run.failed == 1 and strips_of(scene) == []
    assert capsys.readouterr().out.count("attempt") == 3
    assert not any(s.filepath.endswith("broken.mp4") for s in bpy.data.sounds)  # no orphan datablock left
    noise = tmp_path / "noise.wav"
    noise.write_bytes(b"RIFF")
    run, results = run_import(bpy, scene, [noise])
    assert results[0][0] == "failed" and "audio" in results[0][1]


def test_bulk_import_autosave_copies(bpy, extension, scene, clips: Path, tmp_path: Path):
    target = tmp_path / "autosaves"
    run, _ = run_import(bpy, scene, [clips / "clip1.mp4", clips / "voice.mp3"], autosave_dir=target)
    assert sorted(p.name for p in target.iterdir()) == [
        "unsaved_import_0001_of_0002.blend",
        "unsaved_import_0002_of_0002.blend",
    ]
    assert bpy.data.filepath == ""  # a copy was written; the open file is still unsaved
    assert run.autosave_failures == 0


def test_prepare_run_errors_and_the_operator_without_a_folder(bpy, extension, scene, clips: Path, tmp_path: Path):
    from bac_vse_tools.bulk_import import prepare_run

    settings = scene.bac_vse_tools
    assert prepare_run(bpy.context) == (None, "Choose a folder first.")
    with pytest.raises(RuntimeError, match="Choose a folder first"):
        bpy.ops.sequencer.bac_bulk_import()
    settings.import_dir = str(tmp_path / "missing")
    assert prepare_run(bpy.context)[1].startswith("Folder not found")
    empty = tmp_path / "empty"
    empty.mkdir()
    settings.import_dir = str(empty)
    assert prepare_run(bpy.context)[1] == "No video or audio files in that folder."
    settings.import_dir = str(clips)
    settings.autosave = True
    assert prepare_run(bpy.context)[1] == "Autosave is on but no autosave folder is set."
    settings.autosave_dir = str(tmp_path / "saves")
    run, error = prepare_run(bpy.context)
    assert error is None and run.total == 6 and run.autosave_dir == tmp_path / "saves"


# -- sequential proxies ---------------------------------------------------------


def wait_for(path: Path, seconds: float = 60.0) -> None:
    deadline = time.monotonic() + seconds
    while not path.is_file() and time.monotonic() < deadline:
        time.sleep(0.2)
    assert path.is_file(), f"{path} did not appear within {seconds} s"


def test_candidate_strips_scopes_metas_and_duplicates(bpy, extension, scene, clips: Path):
    from bac_vse_tools.sequential_proxies import candidate_strips

    movies = add_movies(scene, clips)
    assert [s.name for s in candidate_strips(scene, "ALL")[0]] == ["clip1", "clip2", "clip3"]
    scene.frame_current = movies[1].frame_final_start
    assert [s.name for s in candidate_strips(scene, "CURRENT")[0]] == ["clip2", "clip3"]
    for s in movies:
        s.select = False
    movies[2].select = True
    assert [s.name for s in candidate_strips(scene, "SELECTED")[0]] == ["clip3"]
    # a second strip on the same file shares the proxy
    top_level(scene.sequence_editor).new_movie("clip1 again", str(clips / "clip1.mp4"), 3, 400)
    names, inside = candidate_strips(scene, "ALL")
    assert [s.name for s in names] == ["clip1", "clip2", "clip3"] and inside == 0
    # a movie inside a meta is left out and counted
    for s in strips_of(scene):
        s.select = s.name == "clip3"
    with sequencer_override(bpy, scene):
        bpy.ops.sequencer.meta_make()
    names, inside = candidate_strips(scene, "ALL")
    assert [s.name for s in names] == ["clip1", "clip2"] and inside == 1


def test_artifact_resolution(bpy, extension, scene, clips: Path, tmp_path: Path):
    from bac_vse_tools.sequential_proxies import artifact_for

    (movie,) = add_movies(scene, clips, ("clip1",))
    seqed = scene.sequence_editor
    movie.use_proxy = True
    assert artifact_for(seqed, movie, 25) == clips / "BL_proxy" / "clip1.mp4" / "proxy_25.avi"
    movie.proxy.use_proxy_custom_directory = True
    movie.proxy.directory = str(tmp_path / "custom")
    assert artifact_for(seqed, movie, 50) == tmp_path / "custom" / "clip1.mp4" / "proxy_50.avi"
    seqed.proxy_storage = "PROJECT"
    seqed.proxy_dir = str(tmp_path / "project")
    assert artifact_for(seqed, movie, 25) == tmp_path / "project" / "clip1.mp4" / "proxy_25.avi"
    seqed.proxy_dir = ""  # Blender's default for project storage: //BL_proxy beside the .blend
    assert artifact_for(seqed, movie, 25).parts[-3:] == ("BL_proxy", "clip1.mp4", "proxy_25.avi")
    assert artifact_for(seqed, movie, 25) == Path(bpy.path.abspath("//BL_proxy")) / "clip1.mp4" / "proxy_25.avi"


class FakeClock:
    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now


def test_proxy_run_builds_each_strip_in_turn(bpy, extension, scene, clips: Path, tmp_path: Path):
    from bac_vse_tools.sequential_proxies import ProxyRun

    movies = add_movies(scene, clips, ("clip1", "clip2"))
    movies[0].use_proxy = True
    movies[0].proxy.build_50 = True  # an existing choice the run must keep
    seqed = scene.sequence_editor
    seqed.proxy_storage = "PROJECT"
    seqed.proxy_dir = str(tmp_path / "proxies")
    clock = FakeClock()
    run = ProxyRun(scene, movies, size=25, stable_time=2.0, timeout=60.0, clock=clock)
    with sequencer_override(bpy, scene):
        assert run.tick() == "started"
        artifact = run.artifact
        assert artifact == tmp_path / "proxies" / "clip1.mp4" / "proxy_25.avi"
        assert run.wait.started == clock.now
        wait_for(artifact)
        assert movies[0].proxy.build_25 and movies[0].proxy.build_50 and movies[0].proxy.use_overwrite
        clock.now += 0.5
        assert run.tick() is None  # seen once: the stable clock starts
        clock.now += 1.0
        assert run.tick() is None
        clock.now += 1.5
        assert run.tick() == "done"
        assert run.tick() == "started" and run.current.name == "clip2"
        wait_for(run.artifact)
        clock.now += 0.5
        assert run.tick() is None
        clock.now += 3.0
        assert run.tick() == "done"
    assert run.done and run.built == 2
    assert run.outcomes == [("clip1", "built"), ("clip2", "built")]
    assert run.summary() == "Finished: 2 built, 0 timed out, 0 skipped"


def test_proxy_run_existing_stale_custom_file_and_timeout(bpy, extension, scene, clips: Path, tmp_path: Path):
    from bac_vse_tools.sequential_proxies import ProxyRun, artifact_for

    (movie,) = add_movies(scene, clips, ("clip1",))
    seqed = scene.sequence_editor
    seqed.proxy_storage = "PROJECT"
    seqed.proxy_dir = str(tmp_path / "proxies")
    movie.use_proxy = True
    stale = artifact_for(seqed, movie, 25)
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"old")
    os.utime(stale, (1_000_000, 1_000_000))

    # Skip Existing (the default) leaves the strip alone.
    run = ProxyRun(scene, [movie], size=25, stable_time=2.0, timeout=60.0, clock=FakeClock())
    with sequencer_override(bpy, scene):
        assert run.tick() == "exists"
    assert run.done and run.skipped == 1 and stale.stat().st_mtime == 1_000_000

    # Without it, Blender rebuilds over the stale file and the wait ignores the old mtime.
    clock = FakeClock()
    run = ProxyRun(scene, [movie], size=25, stable_time=2.0, timeout=60.0, skip_existing=False, clock=clock)
    with sequencer_override(bpy, scene):
        assert run.tick() == "started"
        deadline = time.monotonic() + 60
        while stale.stat().st_mtime == 1_000_000 and time.monotonic() < deadline:
            time.sleep(0.2)
        assert stale.stat().st_mtime != 1_000_000
        clock.now += 0.5
        assert run.tick() is None
        clock.now += 3.0
        assert run.tick() == "done"

    # A strip with a custom proxy file is skipped; a wait that never settles times out.
    movie.proxy.use_proxy_custom_file = True
    run = ProxyRun(scene, [movie], size=25, stable_time=2.0, timeout=5.0, clock=FakeClock())
    with sequencer_override(bpy, scene):
        assert run.tick() == "skipped" and run.done and run.skipped == 1
    movie.proxy.use_proxy_custom_file = False
    clock = FakeClock()
    run = ProxyRun(scene, [movie], size=25, stable_time=2.0, timeout=5.0, skip_existing=False, clock=clock)
    run.trigger = lambda: None  # nothing builds, nothing changes
    with sequencer_override(bpy, scene):
        assert run.tick() == "started"
        clock.now += 4.0
        assert run.tick() is None
        clock.now += 1.5
        assert run.tick() == "timeout" and run.timed_out == 1


def test_proxy_operator_without_strips_is_canceled(bpy, extension, scene):
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_sequential_proxies() == {"CANCELLED"}


# -- separate meta --------------------------------------------------------------


def make_meta(bpy, scene, clips: Path):
    movies = add_movies(scene, clips, ("clip2", "clip3"))  # 1–101 and 102–252
    for s in strips_of(scene):
        s.select = s in movies
    with sequencer_override(bpy, scene):
        bpy.ops.sequencer.meta_make()
    meta = next(s for s in strips_of(scene) if s.type == "META")
    return meta, movies


def test_separate_meta_preserves_trim(bpy, extension, scene, clips: Path):
    from bac_vse_tools.meta_separate import plan_for, separate_meta

    meta, movies = make_meta(bpy, scene, clips)
    meta.frame_final_start, meta.frame_final_end = 50, 150
    plan = plan_for(meta)
    assert [(p.name, p.action, p.start, p.end) for p in plan] == [
        ("clip2", "clip", 50, 101),
        ("clip3", "clip", 102, 150),
    ]
    with sequencer_override(bpy, scene):
        separate_meta(scene.sequence_editor, meta, plan)
    strips = {s.name: s for s in strips_of(scene)}
    assert "MetaStrip" not in strips
    assert (strips["clip2"].frame_final_start, strips["clip2"].frame_final_end) == (50, 101)
    assert (strips["clip3"].frame_final_start, strips["clip3"].frame_final_end) == (102, 150)


def test_separate_meta_removes_children_outside_and_the_operator_runs(bpy, extension, scene, clips: Path):
    from bac_vse_tools.meta_separate import plan_for

    meta, movies = make_meta(bpy, scene, clips)
    meta.frame_final_start, meta.frame_final_end = 110, 200  # clip2 (1–101) lies entirely before
    plan = plan_for(meta)
    assert [(p.name, p.action) for p in plan] == [("clip2", "remove"), ("clip3", "clip")]
    for s in strips_of(scene):
        s.select = False
    meta.select = True
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_separate_meta_preserve_trim() == {"FINISHED"}
    strips = {s.name: s for s in strips_of(scene)}
    assert set(strips) == {"clip3"}
    assert (strips["clip3"].frame_final_start, strips["clip3"].frame_final_end) == (110, 200)


def test_separate_meta_poll_needs_a_selected_meta(bpy, extension, scene, clips: Path):
    add_movies(scene, clips, ("clip1",))
    assert not bpy.ops.sequencer.bac_separate_meta_preserve_trim.poll()
    meta, _ = make_meta(bpy, scene, clips)
    meta.select = True
    assert bpy.ops.sequencer.bac_separate_meta_preserve_trim.poll()


# -- the extension as Blender installs it ----------------------------------------


def test_zip_installs_and_enables_in_a_fresh_blender(bpy, tmp_path: Path):
    """Build the zip by hand (as the README says) and let a second headless Blender install and enable it."""
    archive = tmp_path / "bac_vse_tools-test.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(EXTENSION_DIR.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                zf.write(path, path.relative_to(EXTENSION_DIR))
    script = tmp_path / "install.py"
    script.write_text(
        f"""
import bpy
bpy.ops.extensions.package_install_files(filepath={str(archive)!r}, repo="user_default", enable_on_install=True)
import bl_ext.user_default.bac_vse_tools as ext
assert hasattr(bpy.types, "SEQUENCER_OT_bac_bulk_import"), "operator missing after install"
assert bpy.context.scene.bac_vse_tools.proxy_size == "25"
assert bpy.context.preferences.addons.get("bl_ext.user_default.bac_vse_tools") is not None
assert hasattr(bpy.types, "SEQUENCER_OT_bac_update_qr")
import segno  # the bundled wheel
assert segno.make("https://bac.page/eps", error="m", micro=False).version == 2
print("INSTALLED", ext.__name__)
""",
        encoding="utf-8",
    )
    env = dict(os.environ, HOME=str(tmp_path / "home"))  # a clean user config, so the install is a first install
    proc = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, env=env, timeout=300)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "INSTALLED bl_ext.user_default.bac_vse_tools" in proc.stdout


# -- BAC assets ------------------------------------------------------------------------------


def _asset_library(bpy, folder: Path) -> None:
    """Two revisions of a small asset file: a scene whose object has the lower thirds' QR and pointer inputs."""
    group = bpy.data.node_groups.new("Test Lower Third", "GeometryNodeTree")
    io = group.interface
    io.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    for name, kind in (
        ("QR URL", "String"),
        ("QR Image", "Image"),
        ("QR Encoded URL", "String"),
        ("Pointer", "Bool"),
        ("Pointer Position", "Vector"),
    ):
        sock = io.new_socket(name, in_out="INPUT", socket_type=f"NodeSocket{kind}")
        if kind == "Vector" and hasattr(sock, "dimensions"):
            sock.dimensions = 2
    io.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    group.links.new(group.nodes.new("NodeGroupInput").outputs[0], group.nodes.new("NodeGroupOutput").inputs[0])
    folder.mkdir(parents=True, exist_ok=True)
    for revision, names in (("v0r1", ["BAC Old"]), ("v0r2", ["BAC Test QR", "BAC Test Preview"])):
        scenes = set()
        for name in names:
            sc = bpy.data.scenes.new(name)
            sc.render.resolution_x, sc.render.resolution_y = 3840, 2160
            sc.frame_start, sc.frame_end = 1, 50
            ob = bpy.data.objects.new(name, bpy.data.meshes.new(name))
            sc.collection.objects.link(ob)
            ob.modifiers.new("BAC Lower Third", "NODES").node_group = group
            scenes.add(sc)
        bpy.data.libraries.write(str(folder / "lower-thirds" / f"bac-test-{revision}.blend"), scenes)
        for sc in scenes:
            bpy.data.scenes.remove(sc)
    bpy.data.node_groups.remove(group)


def test_assets_registration(bpy, extension):
    for op in (
        "add_asset",
        "update_qr",
        "pointer_to_cursor",
        "bake_strip",
        "add_markdown",
        "fit_to_window",
        "add_recap",
    ):
        assert hasattr(bpy.types, f"SEQUENCER_OT_bac_{op}"), op
    assert bpy.types.BAC_PT_vse_assets.bl_category == "VSE Tools"
    settings = bpy.context.scene.bac_vse_tools
    assert settings.md_layout == "full" and settings.md_theme == "dark" and settings.fade_frames == 6
    assert settings.bl_rna.properties["page_seconds"].name.endswith("(s)")


def test_add_asset_qr_and_pointer(bpy, extension, scene, tmp_path: Path):
    from bac_vse_tools import bac_assets

    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "lower-thirds").mkdir()
    (tmp_path / "lib" / "render").mkdir()  # skipped
    _asset_library(bpy, tmp_path / "lib")
    assert [p.name for p in bac_assets.library_blends(tmp_path / "lib")] == ["bac-test-v0r2.blend"]

    os.environ["BAC_ASSET_LIBRARY"] = str(tmp_path / "lib")  # the extension's preference when installed
    assert bac_assets.library_folder(bpy.context) == tmp_path / "lib"
    items = bac_assets.asset_items(None, bpy.context)
    assert [i[1] for i in items] == ["BAC Test QR"]  # no older revision, no preview

    scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
    scene.frame_current = 30
    scene.render.sequencer_gl_preview = "SOLID"  # a new file's default: grey shapes in the preview
    asset = f"{tmp_path / 'lib' / 'lower-thirds' / 'bac-test-v0r2.blend'}::BAC Test QR"
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_add_asset(asset=asset) == {"FINISHED"}
    strip = next(s for s in strips_of(scene) if s.type == "SCENE")
    assert strip.frame_start == 30 and strip.channel == 2 and strip.blend_type == "ALPHA_OVER"
    assert scene.render.sequencer_gl_preview == "RENDERED"
    lt = strip.scene

    ob, mod, ids = next(bac_assets.modifiers_with(lt.objects, bac_assets.QR_INPUTS))
    bac_assets.set_input(mod, ids["QR URL"], "https://bac.page/eps")
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_update_qr() == {"FINISHED"}
    img = bac_assets.get_input(mod, ids["QR Image"])
    assert img is not None and tuple(img.size) == (25, 25) and img.packed_file is not None
    assert bac_assets.get_input(mod, ids["QR Encoded URL"]) == "https://bac.page/eps"
    import segno

    rows = segno.make("https://bac.page/eps", error="m", micro=False).matrix
    px = list(img.pixels)
    top_left = px[(24 * 25) * 4]  # the last row in Blender is the code's first
    assert (top_left < 0.5) == bool(rows[0][0])

    window = bpy.context.window_manager.windows[0]
    area = window.screen.areas[0]
    area.type = "SEQUENCE_EDITOR"
    area.spaces.active.view_type = "PREVIEW"
    area.spaces.active.cursor_location = (480.0, -270.0)
    scene.sequence_editor.active_strip = strip
    region = next(r for r in area.regions if r.type == "WINDOW")
    with bpy.context.temp_override(window=window, area=area, region=region, scene=scene):
        assert bpy.ops.sequencer.bac_pointer_to_cursor() == {"FINISHED"}
    assert bac_assets.get_input(mod, ids["Pointer"]) is True
    pos = tuple(bac_assets.get_input(mod, ids["Pointer Position"]))[:2]
    assert pos == pytest.approx((2880, 540), abs=1)
    area.spaces.active.view_type = "SEQUENCER"


def _scene_file(bpy, path: Path, scenes: dict[str, str | None]) -> None:
    """A .blend with the named scenes, each rendering with the given engine."""
    path.parent.mkdir(parents=True, exist_ok=True)
    made = set()
    for name, engine in scenes.items():
        sc = bpy.data.scenes.new(name)
        if engine:  # None: the default, EEVEE under either of its names (4.2 to 4.5: BLENDER_EEVEE_NEXT)
            sc.render.engine = engine
        sc.frame_start, sc.frame_end = 1, 20
        made.add(sc)
    bpy.data.libraries.write(str(path), made)
    for sc in made:
        bpy.data.scenes.remove(sc)


def _frames(bpy, folder: Path, count: int, width: int = 64) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for n in range(1, count + 1):
        img = bpy.data.images.new(f"frame {n}", width, width * 9 // 16, alpha=True)
        img.filepath_raw = str(folder / f"intro_{n:04d}.png")
        img.file_format = "PNG"
        img.save()
        bpy.data.images.remove(img)


def test_add_asset_takes_a_rendered_asset_as_its_frames(bpy, extension, scene, tmp_path: Path, monkeypatch):
    """The intro renders with Cycles through its own compositor: it comes in as its rendered frames."""
    from bac_vse_tools import bac_assets

    lib = tmp_path / "lib"
    blend = lib / "intro" / "bac-intro-v3r2.blend"
    _scene_file(bpy, blend, {"BAC Intro": "CYCLES", "BAC Intro Earth": "CYCLES", "BAC Intro Sky": "CYCLES"})
    (lib / "intro" / "render" / "plates").mkdir(parents=True)
    _frames(bpy, lib / "intro" / "render" / "intro-v3r1", 2)  # an older revision's render
    monkeypatch.setenv("BAC_ASSET_LIBRARY", str(lib))
    items = bac_assets.asset_items(None, bpy.context)
    assert [i[1] for i in items] == ["BAC Intro – not rendered yet", "BAC Intro – 2 frames, older v3r1"]
    scenes = len(bpy.data.scenes)
    with sequencer_override(bpy, scene), pytest.raises(RuntimeError, match="not rendered yet"):
        bpy.ops.sequencer.bac_add_asset(asset=items[0][0])
    assert strips_of(scene) == [] and len(bpy.data.scenes) == scenes

    _frames(bpy, lib / "intro" / "render" / "intro-v3r2", 4)
    _frames(bpy, lib / "intro" / "render" / "intro-v3r2-sponsored", 6)
    items = bac_assets.asset_items(None, bpy.context)
    assert [i[1] for i in items] == [
        "BAC Intro – 4 frames",
        "BAC Intro Sponsored – 6 frames",
        "BAC Intro – 2 frames, older v3r1",
    ]
    scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
    scene.render.sequencer_gl_preview = "SOLID"
    scene.frame_current = 10
    for item in items[:2]:
        with sequencer_override(bpy, scene):
            assert bpy.ops.sequencer.bac_add_asset(asset=item[0]) == {"FINISHED"}
    first, second = sorted(strips_of(scene), key=lambda s: s.channel)
    assert (first.type, first.name, first.frame_final_start, first.frame_final_duration) == (
        "IMAGE",
        "BAC Intro",
        10,
        4,
    )
    assert (second.name, second.frame_final_duration, second.channel) == ("BAC Intro Sponsored", 6, first.channel + 1)
    assert [e.filename for e in first.elements] == [f"intro_{n:04d}.png" for n in (1, 2, 3, 4)]
    assert first.blend_type == "ALPHA_OVER" and first.transform.scale_x == pytest.approx(1920 / 64)
    assert len(bpy.data.scenes) == scenes  # no Cycles scene came along
    assert scene.render.sequencer_gl_preview == "SOLID"  # image strips need no Rendered preview


def test_add_asset_refuses_a_slow_scene_and_keeps_solid_beside_one(bpy, extension, scene, tmp_path: Path, monkeypatch):
    from bac_vse_tools import bac_assets

    lib = tmp_path / "lib"
    _scene_file(bpy, lib / "extra" / "bac-slow-v0r1.blend", {"BAC Slow": "CYCLES", "BAC Slow Earth": "CYCLES"})
    _scene_file(bpy, lib / "lower-thirds" / "bac-quick-v0r1.blend", {"BAC Quick": None})
    monkeypatch.setenv("BAC_ASSET_LIBRARY", str(lib))
    scenes = set(bpy.data.scenes)
    for _ in range(2):  # the second append names its scenes .001: still none may stay
        with sequencer_override(bpy, scene), pytest.raises(RuntimeError, match="Cycles"):
            bpy.ops.sequencer.bac_add_asset(asset=f"{lib / 'extra' / 'bac-slow-v0r1.blend'}::BAC Slow")
        assert strips_of(scene) == [] and set(bpy.data.scenes) == scenes

    # an edit that already holds a Cycles scene strip: Rendered would render it at every step
    earth = bpy.data.scenes.new("Earth")
    earth.render.engine = "CYCLES"
    slow = top_level(scene.sequence_editor).new_scene("Earth", earth, 5, 1)
    scene.render.sequencer_gl_preview = "SOLID"
    quick = f"{lib / 'lower-thirds' / 'bac-quick-v0r1.blend'}::BAC Quick"
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_add_asset(asset=quick) == {"FINISHED"}
    assert scene.render.sequencer_gl_preview == "SOLID"
    assert [s.name for s in bac_assets.slow_scene_strips(scene)] == ["Earth"]
    slow.mute = True
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_add_asset(asset=quick) == {"FINISHED"}
    assert scene.render.sequencer_gl_preview == "RENDERED"
    added = [s.scene.name for s in strips_of(scene) if s.type == "SCENE" and s.scene is not earth]
    assert sorted(added) == ["BAC Quick", "BAC Quick.001"]  # the scene asked for, both times
    top_level(scene.sequence_editor).remove(slow)
    bpy.data.scenes.remove(earth)


def test_tools_work_on_the_sequencer_scene(bpy, extension, scene):
    """Blender 5: the sequencer shows the workspace's sequencer scene, not always the window's."""
    from bac_vse_tools import _common, settings

    window = bpy.context.window_manager.windows[0]
    if not hasattr(window.workspace, "sequencer_scene"):
        assert _common.edit_scene(bpy.context) is bpy.context.scene
        return
    other = bpy.data.scenes.new("Not the Edit")
    kept = window.workspace.sequencer_scene
    try:
        window.workspace.sequencer_scene = other
        other.bac_vse_tools.page_seconds = 9.0
        assert _common.edit_scene(bpy.context) is other and bpy.context.scene is scene
        assert settings.settings_of(bpy.context).page_seconds == pytest.approx(9.0)
        assert not _common.has_sequencer(bpy.context)
        window.workspace.sequencer_scene = None
        assert _common.edit_scene(bpy.context) is scene and _common.has_sequencer(bpy.context)
    finally:
        window.workspace.sequencer_scene = kept
        bpy.data.scenes.remove(other)


def test_md_card_command_looks_in_local_bin(bpy, extension, tmp_path: Path, monkeypatch):
    from bac_vse_tools import bac_assets

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    assert bac_assets.md_card_command("bac-md-card") == ["bac-md-card"]  # not found: the error names it
    local = tmp_path / ".local" / "bin" / "bac-md-card"
    local.parent.mkdir(parents=True)
    local.write_text("#!/bin/sh\n")
    local.chmod(0o755)
    assert bac_assets.md_card_command("bac-md-card") == [str(local)]
    assert bac_assets.md_card_command("/opt/x/bac-md-card --design /d") == ["/opt/x/bac-md-card", "--design", "/d"]
    assert bac_assets.md_card_command("") == [str(local)]


def _card(bpy, folder: Path, layout: str, pages: int, size=(3840, 2160)) -> Path:
    import json

    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for i in range(pages):
        img = bpy.data.images.new(f"page {i}", 64, 36 if layout != "credits" else 144, alpha=True)
        img.filepath_raw = str(folder / f"page-{i + 1:02d}.png")
        img.file_format = "PNG"
        img.save()
        names.append(f"page-{i + 1:02d}.png")
    if layout == "credits-left":
        blank = bpy.data.images.new("card", 64, 36, alpha=True)
        blank.filepath_raw = str(folder / "card.png")
        blank.file_format = "PNG"
        blank.save()
    window = [192, 580, 1776, 1000] if layout in ("left", "right") else None
    page_size = [size[0], size[1] * 4] if layout == "credits" else list(size)
    (folder / "card.json").write_text(
        json.dumps(
            {
                "layout": layout,
                "theme": "dark",
                "size": list(size),
                "pages": names,
                "page_size": page_size,
                "window": window,
                "motion": {"credits": "credits-scroll", "credits-left": "credits-pages"}.get(layout, "pages"),
                "card": "card.png" if layout == "credits-left" else None,
            }
        )
    )
    return folder / "card.json"


def test_add_markdown_pages_scroll_and_fit(bpy, extension, scene, clips: Path, tmp_path: Path):
    from bac_vse_tools import bac_assets

    source = tmp_path / "notes.md"
    source.write_text("# Notes\n", encoding="utf-8")
    _card(bpy, tmp_path / "notes.cards" / "left-dark", "left", 2)
    _card(bpy, tmp_path / "notes.cards" / "credits-dark", "credits", 1)
    scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
    s = scene.bac_vse_tools
    s.md_file, s.md_layout, s.page_seconds, s.fade_frames = str(source), "left", 2.0, 4
    scene.frame_current = 1
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_add_markdown(render=False) == {"FINISHED"}
    pages = sorted((x for x in strips_of(scene) if x.type == "IMAGE"), key=lambda x: x.frame_final_start)
    assert [(p.frame_final_start, p.frame_final_end) for p in pages] == [(1, 49), (49, 97)]
    assert pages[0].transform.scale_x == pytest.approx(0.5) and pages[0].get("bac_card")

    movie = add_movies(scene, clips, names=("clip1",))[0]
    for x in strips_of(scene):
        x.select = x in (movie, pages[0])
    scene.sequence_editor.active_strip = pages[0]
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_fit_to_window() == {"FINISHED"}
    assert movie.transform.offset_x == pytest.approx(-420) and movie.transform.offset_y == pytest.approx(0)
    src_w = movie.elements[0].orig_width
    assert movie.transform.scale_x == pytest.approx(max(888 / src_w, 500 / movie.elements[0].orig_height))

    s.md_layout = "credits"
    scene.frame_current = 200
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_add_markdown(render=False) == {"FINISHED"}
    scroll = next(x for x in strips_of(scene) if x.type == "IMAGE" and x.frame_final_start == 200)
    action = scene.animation_data.action
    assert action is not None
    scene.frame_set(200)
    low, alpha = scroll.transform.offset_y, scroll.blend_alpha
    scene.frame_set(scroll.frame_final_end - 1)
    assert low < -540 and scroll.transform.offset_y > 540 and alpha == pytest.approx(0)
    curve = bac_assets.fcurve(scroll.transform, "offset_y")
    assert [k.interpolation for k in curve.keyframe_points][:2] == ["LINEAR", "QUAD"]
    assert curve.keyframe_points[1].easing == "EASE_OUT"


def test_add_markdown_credits_pages(bpy, extension, scene, tmp_path: Path):
    from bac_vse_tools import bac_assets

    source = tmp_path / "thanks.md"
    source.write_text("# Thank You\n", encoding="utf-8")
    _card(bpy, tmp_path / "thanks.cards" / "credits-left-dark", "credits-left", 3)
    scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
    scene.render.fps, scene.render.fps_base = 25, 1.0
    s = scene.bac_vse_tools
    s.md_file, s.md_layout, s.page_seconds, s.credits_fade = str(source), "credits-left", 4.0, 10
    scene.frame_current = 1
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_add_markdown(render=False) == {"FINISHED"}
    pages = sorted((x for x in strips_of(scene) if x.type == "IMAGE"), key=lambda x: x.frame_final_start)
    card = next(p for p in pages if p.name.endswith("card"))
    pages = [p for p in pages if p != card]
    assert [(p.channel, p.frame_final_start, p.frame_final_end) for p in pages] == [
        (3, 1, 101),
        (3, 101, 201),
        (3, 201, 301),
    ]
    assert (card.channel, card.frame_final_start, card.frame_final_end) == (2, 41, 291)
    scene.frame_set(1)
    assert pages[0].blend_alpha == pytest.approx(0) and pages[0].transform.offset_y == pytest.approx(-60)
    scene.frame_set(60)
    assert pages[0].blend_alpha == pytest.approx(1) and pages[0].transform.offset_y == pytest.approx(0)
    scene.frame_set(103)
    assert 0 < pages[1].blend_alpha < 1
    assert bac_assets.fcurve(pages[1].transform, "offset_y") is None


def _recap_library(bpy, folder: Path) -> None:
    """A library file with a stand-in BAC Recap group (Image in, Image out)."""
    folder.mkdir(parents=True, exist_ok=True)
    group = bpy.data.node_groups.new("BAC Recap", "CompositorNodeTree")
    group.interface.new_socket("Image", in_out="INPUT", socket_type="NodeSocketColor")
    group.interface.new_socket("Title", in_out="INPUT", socket_type="NodeSocketString")
    group.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    gi, go = group.nodes.new("NodeGroupInput"), group.nodes.new("NodeGroupOutput")
    group.links.new(gi.outputs[0], go.inputs[0])
    bpy.data.libraries.write(str(folder / "bac-recap-v0r1.blend"), {group})
    bpy.data.node_groups.remove(group)


def test_add_recap_wraps_the_strips_in_a_meta(bpy, extension, scene, clips: Path, tmp_path: Path, monkeypatch):
    from bac_vse_tools import bac_assets

    if not bac_assets.recap_supported():
        with sequencer_override(bpy, scene):
            assert not bpy.ops.sequencer.bac_add_recap.poll()
        pytest.skip("the recap needs Blender 5.2")
    _recap_library(bpy, tmp_path / "lib" / "recap")
    monkeypatch.setenv("BAC_ASSET_LIBRARY", str(tmp_path / "lib"))
    movie = add_movies(scene, clips, names=("clip1",))[0]
    movie.channel = 3
    start, end = movie.frame_final_start, movie.frame_final_end
    for x in strips_of(scene):
        x.select = x == movie
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_add_recap() == {"FINISHED"}
    meta = scene.sequence_editor.active_strip
    assert meta.type == "META" and [x.name for x in meta.strips] == [movie.name]
    assert (meta.channel, meta.frame_final_start, meta.frame_final_end) == (3, start, end)
    assert meta.blend_type == "ALPHA_OVER" and bac_assets.has_recap(meta)
    assert meta.modifiers[0].node_group.name == "BAC Recap"
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_add_recap() == {"CANCELLED"}  # once is enough


def test_add_and_export_thumbnail(bpy, extension, scene, tmp_path: Path, monkeypatch):
    from bac_vse_tools import bac_assets

    if not bac_assets.recap_supported():
        with sequencer_override(bpy, scene):
            assert not bpy.ops.sequencer.bac_add_thumbnail.poll()
        pytest.skip("the thumbnail needs Blender 5.2")
    folder = tmp_path / "lib" / "thumbnail"
    folder.mkdir(parents=True)
    group = bpy.data.node_groups.new("BAC Thumbnail", "CompositorNodeTree")
    group.interface.new_socket("Image", in_out="INPUT", socket_type="NodeSocketColor")
    group.interface.new_socket("Eyebrow", in_out="INPUT", socket_type="NodeSocketString")
    group.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    gi, go = group.nodes.new("NodeGroupInput"), group.nodes.new("NodeGroupOutput")
    group.links.new(gi.outputs[0], go.inputs[0])
    bpy.data.libraries.write(str(folder / "bac-thumbnail-v0r1.blend"), {group})
    bpy.data.node_groups.remove(group)
    monkeypatch.setenv("BAC_ASSET_LIBRARY", str(tmp_path / "lib"))
    edit = tmp_path / "s03e11" / "edit.blend"
    edit.parent.mkdir()
    bpy.ops.wm.save_as_mainfile(filepath=str(edit))
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = 320, 180, 50
    color = scene.sequence_editor.strips.new_effect(name="c", type="COLOR", channel=4, frame_start=1, length=100)
    color.color = (0.8, 0.3, 0.1)
    scene.frame_current = 10
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_add_thumbnail() == {"FINISHED"}
        assert bpy.ops.sequencer.bac_add_thumbnail() == {"FINISHED"}  # a variant
    first, second = (x for x in strips_of(scene) if x.type == "ADJUSTMENT")
    assert (first.name, second.name) == ("BAC Thumbnail", "BAC Thumbnail B")
    assert (first.channel, first.frame_final_start, first.frame_final_end) == (5, 10, 35) and second.channel == 6
    ident = bac_assets.group_input_ids(first.modifiers[0].node_group)["Eyebrow"]
    assert bac_assets.get_input(first.modifiers[0], ident) == "DEVLOG · S03E11"
    scene.sequence_editor.active_strip = first
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_export_thumbnail() == {"FINISHED"}
    out = edit.parent / "thumbnail"
    assert sorted(p.name for p in out.iterdir()) == [
        "s03e11 thumb 2mb.jpg",
        "s03e11 thumb.jpg",
        "s03e11 thumb.png",
        "s03e11 thumb.webp",
    ]
    picture = bpy.data.images.load(str(out / "s03e11 thumb.png"))
    assert tuple(picture.size) == (320, 180)  # full size, whatever the preview percentage
    assert first.mute and not second.mute and scene.frame_current == 10
    assert scene.render.resolution_percentage == 50


def _stinger_library(root: Path) -> Path:
    import wave

    audio = root / "intro" / "audio"
    for frames, folder in ((100, "100f-Unsponsored"), (165, "165f-Sponsored")):
        for track in ("5", "8"):
            base = audio / folder / f"Track-{track}"
            for sub, part in (("Stems", "Music"), ("Stems", "Transition"), ("Alternate", "Clean-Music")):
                path = base / sub / f"BAC-T{track}-{frames}f-{part}.wav"
                path.parent.mkdir(parents=True, exist_ok=True)
                with wave.open(str(path), "wb") as w:
                    w.setnchannels(2)
                    w.setsampwidth(2)
                    w.setframerate(48000)
                    w.writeframes(b"\0\0\0\0" * (frames * 48000 // 25))
    return audio


def test_add_intro_stinger(bpy, extension, scene, tmp_path: Path, monkeypatch):
    from bac_vse_tools import bac_assets

    audio = _stinger_library(tmp_path / "lib")
    monkeypatch.setenv("BAC_ASSET_LIBRARY", str(tmp_path / "lib"))
    scene.render.fps, scene.render.fps_base = 25, 1.0
    seqed = scene.sequence_editor
    try:
        intro = seqed.strips.new_effect(name="BAC Intro", type="COLOR", channel=3, frame_start=11, length=165)
    except TypeError:  # before 5.0: the end frame instead of the length
        intro = top_level(seqed).new_effect(name="BAC Intro", type="COLOR", channel=3, frame_start=11, frame_end=176)
    seqed.active_strip = intro
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_add_stinger() == {"FINISHED"}
    music, transition = (x for x in strips_of(scene) if x.type == "SOUND")
    assert (music.name, transition.name) == ("BAC Stinger Music", "BAC Stinger Transition")
    assert music.frame_final_start == transition.frame_final_start == 11
    assert music.frame_final_duration == 165 and transition.channel == music.channel + 1
    assert Path(bpy.path.abspath(music.sound.filepath)).name == "BAC-T5-165f-Music.wav"
    s = scene.bac_vse_tools
    s.stinger_track, s.stinger_clean = "8", True
    s.stinger_music_db, s.stinger_transition_db = -6.0, 3.0
    clean = audio / "165f-Sponsored/Track-8/Alternate/BAC-T8-165f-Clean-Music.wav"
    assert Path(bpy.path.abspath(music.sound.filepath)).resolve() == clean.resolve()
    assert Path(bpy.path.abspath(transition.sound.filepath)).name == "BAC-T8-165f-Transition.wav"
    assert abs(music.volume - 0.501) < 1e-3 and abs(transition.volume - 1.413) < 1e-3
    with sequencer_override(bpy, scene):  # again at the same intro: replaces, does not stack
        assert bpy.ops.sequencer.bac_add_stinger() == {"FINISHED"}
    assert len([x for x in strips_of(scene) if x.type == "SOUND"]) == 2
    seqed.active_strip = None
    intro.select = False
    scene.frame_current = 400
    s.stinger_length = "100"
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_add_stinger() == {"FINISHED"}
    late = [x for x in strips_of(scene) if x.type == "SOUND" and x.frame_final_start == 400]
    assert len(late) == 2 and all(x.frame_final_duration == 100 for x in late)
    assert len(bac_assets.stinger_strips(scene)) == 4


def test_bake_scene_strip(bpy, extension, scene, tmp_path: Path):
    bpy.ops.wm.save_as_mainfile(filepath=str(tmp_path / "edit.blend"))
    scene = bpy.context.scene
    src = bpy.data.scenes.new("BAC Bake Source")
    src.render.engine = "BLENDER_WORKBENCH"
    src.render.resolution_x, src.render.resolution_y, src.render.resolution_percentage = 64, 36, 100
    src.frame_start, src.frame_end = 1, 3
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    src.collection.objects.link(cam)
    src.camera = cam
    scene.render.resolution_x, scene.render.resolution_y = 128, 72
    seqed = scene.sequence_editor or scene.sequence_editor_create()
    strip = top_level(seqed).new_scene("BAC Bake Source", src, 2, 10)
    for x in strips_of(scene):
        x.select = x == strip
    with sequencer_override(bpy, scene):
        assert bpy.ops.sequencer.bac_bake_strip() == {"FINISHED"}
    files = sorted((tmp_path / "bac-baked" / "BAC_Bake_Source").glob("frame_*.png"))
    assert len(files) == 3
    baked = next(x for x in strips_of(scene) if x.type == "IMAGE")
    assert baked.frame_final_start == 10 and baked.frame_final_duration == 3 and strip.mute
    assert baked.transform.scale_x == pytest.approx(2.0)

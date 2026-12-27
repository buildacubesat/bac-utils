# SPDX-License-Identifier: MIT
"""The pure parts of bac-vse-tools, on any Python."""

from __future__ import annotations

from pathlib import Path

import pytest


def test_media_kind_and_listing(logic, tmp_path: Path):
    for name in ("b.MP4", "a.mov", "c.wav", "notes.txt", ".hidden.mp4", "d.MKV"):
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "deep.mp4").write_bytes(b"")
    assert logic.media_kind(Path("x.MP4")) == "video"
    assert logic.media_kind(Path("x.flac")) == "audio"
    assert logic.media_kind(Path("x.txt")) is None
    assert [p.name for p in logic.list_media(tmp_path)] == ["a.mov", "b.MP4", "c.wav", "d.MKV"]
    for name in ("clip10.mp4", "clip2.mp4", "Clip1.mp4"):
        (tmp_path / name).write_bytes(b"")
    names = [p.name for p in logic.list_media(tmp_path)]
    assert names[3:6] == ["Clip1.mp4", "clip2.mp4", "clip10.mp4"]  # natural order, case-insensitive


def test_min_frames_and_fps_settings(logic):
    assert logic.min_frames(0, 25) == 0
    assert logic.min_frames(5.0, 25) == 125
    assert logic.min_frames(0.01, 25) == 1
    assert logic.fps_settings(25) == (25, 1.0)
    assert logic.fps_settings(29.97) == (30, pytest.approx(1.001, abs=1e-5))
    assert logic.fps_settings(23.976) == (24, pytest.approx(1.001, abs=1e-5))
    assert logic.fps_settings(59.94) == (60, pytest.approx(1.001, abs=1e-5))
    with pytest.raises(ValueError):
        logic.fps_settings(0)


def test_autosave_name(logic):
    assert logic.autosave_name("/x/edit v3.blend", 7, 120) == "edit v3_import_0007_of_0120.blend"
    assert logic.autosave_name("", 1, 2) == "unsaved_import_0001_of_0002.blend"


def test_proxy_artifact_paths(logic):
    src = "/media/shoot/clip.mp4"
    assert logic.proxy_artifact(src, 25) == Path("/media/shoot/BL_proxy/clip.mp4/proxy_25.avi")
    assert logic.proxy_artifact(src, 50, custom_dir="/p", use_custom_dir=True) == Path("/p/clip.mp4/proxy_50.avi")
    assert logic.proxy_artifact(src, 25, custom_dir="/p", use_custom_dir=False).parts[-3] == "BL_proxy"
    assert logic.proxy_artifact(src, 100, storage="PROJECT", project_dir="/all") == Path("/all/clip.mp4/proxy_100.avi")
    # project storage always needs the resolved directory (the caller turns "" into //BL_proxy)
    with pytest.raises(ValueError):
        logic.proxy_artifact(src, 25, storage="PROJECT", project_dir="")


def test_proxy_wait_fresh_file(logic):
    wait = logic.ProxyWait(started=100.0, before_mtime=None, stable_time=2.0, timeout=180.0)
    assert wait.observe(100.5, None) == "waiting"  # not there yet
    assert wait.observe(101.0, 101.0) == "waiting"  # appeared: the clock starts
    assert wait.observe(102.0, 101.9) == "waiting"  # still being written
    assert wait.observe(103.0, 101.9) == "waiting"  # unchanged for 1 s
    assert wait.observe(104.0, 101.9) == "done"  # unchanged for 2 s


def test_proxy_wait_ignores_a_stale_proxy(logic):
    wait = logic.ProxyWait(started=100.0, before_mtime=50.0, stable_time=2.0, timeout=180.0)
    assert wait.observe(101.0, 50.0) == "waiting"  # the old file is not the new build
    assert wait.observe(110.0, 50.0) == "waiting"
    assert wait.observe(111.0, 110.5) == "waiting"
    assert wait.observe(114.0, 110.5) == "done"


def test_proxy_wait_times_out_with_and_without_a_file(logic):
    absent = logic.ProxyWait(started=0.0, before_mtime=None, stable_time=2.0, timeout=10.0)
    assert absent.observe(9.0, None) == "waiting"
    assert absent.observe(10.5, None) == "timeout"
    stale = logic.ProxyWait(started=0.0, before_mtime=1.0, stable_time=2.0, timeout=10.0)
    assert stale.observe(10.5, 1.0) == "timeout"  # the 1.x add-on waited forever here
    changing = logic.ProxyWait(started=0.0, before_mtime=None, stable_time=2.0, timeout=10.0)
    for t in range(1, 10):
        assert changing.observe(float(t), float(t)) == "waiting"
    assert changing.observe(10.5, 10.5) == "timeout"


def test_trim_plan(logic):
    plan = logic.trim_plan(
        20,
        80,
        [
            ("inside", 30, 50),
            ("left", 10, 30),
            ("right", 70, 100),
            ("both", 0, 200),
            ("before", 0, 20),
            ("after", 80, 90),
        ],
    )
    by_name = {p.name: p for p in plan}
    assert by_name["inside"].action == "keep" and (by_name["inside"].start, by_name["inside"].end) == (30, 50)
    assert by_name["left"].action == "clip" and (by_name["left"].start, by_name["left"].end) == (20, 30)
    assert by_name["right"].action == "clip" and (by_name["right"].start, by_name["right"].end) == (70, 80)
    assert by_name["both"].action == "clip" and (by_name["both"].start, by_name["both"].end) == (20, 80)
    assert by_name["before"].action == "remove"  # ends exactly at the meta's start: exclusive end
    assert by_name["after"].action == "remove"
    assert logic.count_actions(plan) == {"keep": 1, "clip": 3, "remove": 2}
    assert logic.trim_plan(0, 10, []) == []


# -- BAC assets --------------------------------------------------------------------------------


def test_latest_versions_per_folder_and_name(logic):
    paths = [
        Path(p)
        for p in (
            "/v/lt/lt-v0r5.blend",
            "/v/lt/lt-v0r6.blend",
            "/v/lt/lt-v0r10.blend",
            "/v/intro/intro-v3r13.blend",
            "/v/intro/intro-v3r9.blend",
            "/v/x/plain.blend",
        )
    ]
    assert [p.name for p in logic.latest_versions(paths)] == ["intro-v3r13.blend", "lt-v0r10.blend", "plain.blend"]


def test_appended_scene(logic):
    second = ["BAC Intro Earth.001", "BAC Intro Sky.001", "BAC Intro.001"]  # the order of bpy.data.scenes
    assert logic.appended_scene("BAC Intro", second) == "BAC Intro.001"
    assert logic.appended_scene("BAC Intro", ["BAC Intro", "BAC Intro Earth"]) == "BAC Intro"
    assert logic.appended_scene("BAC LT Dark", ["BAC LT Dark QR.002"]) is None


def test_rendered_assets(logic, tmp_path: Path):
    intro = tmp_path / "intro"
    blend = intro / "bac-intro-v3r13.blend"
    assert not logic.is_rendered_asset(blend)
    for name, count in (
        ("intro-v3r13", 3),
        ("intro-v3r13-sponsored", 5),
        ("intro-v3r11", 2),
        ("plates", 4),
        ("sky-v3r13", 2),
    ):
        (intro / "render" / name).mkdir(parents=True)
        for n in range(1, count + 1):
            (intro / "render" / name / f"intro_{n:04d}.png").write_bytes(b"")
    (intro / "render" / "intro-v3r13" / "notes.txt").write_bytes(b"")
    (intro / "render" / "intro-v3r13" / "other_0001.png").write_bytes(b"")  # a stray file: the larger sequence wins
    (intro / "render" / "intro-v3r12").mkdir()  # empty: not rendered
    (intro / "render" / "3.8-test0001.png").write_bytes(b"")
    assert logic.is_rendered_asset(blend)
    assert [p.name for p in logic.frame_files(intro / "render" / "intro-v3r13")] == [
        f"intro_{n:04d}.png" for n in (1, 2, 3)
    ]
    found = logic.render_folders(blend)
    assert [(f.name, variant, own) for f, variant, _, own in found] == [
        ("intro-v3r13", "", True),
        ("intro-v3r13-sponsored", "sponsored", True),
        ("intro-v3r11", "", False),
    ]
    assert logic.rendered_strip_name("BAC Intro", "") == "BAC Intro"
    assert logic.rendered_strip_name("BAC Intro", "sponsored") == "BAC Intro Sponsored"
    assert logic.render_folders(tmp_path / "lower-thirds" / "bac-lower-thirds-v0r6.blend") == []


def test_is_asset_scene(logic):
    assert logic.is_asset_scene("BAC LT Dark QR") and logic.is_asset_scene("BAC Intro")
    for name in ("BAC LT Preview", "BAC Intro Earth", "BAC Intro Sky", "Scene"):
        assert not logic.is_asset_scene(name)


def test_cursor_to_asset_pixels_and_units(logic):
    assert logic.cursor_to_asset((0, 0), (1920, 1080)) == (1920, 1080)
    assert logic.cursor_to_asset((480, -270), (1920, 1080)) == (2880, 540)
    assert logic.cursor_to_asset((0.25, -0.25), (1920, 1080)) == (2880, 540)  # preview units


def test_window_in_edit_and_cover_fit(logic):
    cx, cy, w, h = logic.window_in_edit((192, 580, 1776, 1000), (1920, 1080))
    assert (cx, cy, w, h) == (-420, 0, 888, 500)  # middle at x 1080 of 3840, y 1080 of 2160
    scale, crop = logic.cover_fit((1920, 1080), (888, 500))
    assert scale == pytest.approx(500 / 1080) and crop[2:] == (0, 0) and crop[0] == crop[1] > 0
    scale, crop = logic.cover_fit((1000, 1000), (1600, 900))
    assert scale == pytest.approx(1.6) and crop == (0, 0, 219, 219)
    with pytest.raises(ValueError):
        logic.cover_fit((0, 10), (10, 10))


def test_credits_scroll_fits_rises_into_the_middle(logic):
    # 1080p edit, half scale: a 1600 px column is 800 px, it fits; rise 120 -> 60, speed 150 -> 75 px/s
    length, keys, alpha = logic.credits_scroll(1600, 1080, 0.5, speed=150, rise=120, hold=4, fade=20, fps=25)
    assert keys == [(0, -60.0, "EASE_OUT"), (40, 0.0, None)]  # 2 * 60 / 75 s = 1.6 s
    assert length == 40 + 100 + 20
    assert alpha == [(0, 0.0), (20, 1.0), (140, 1.0), (160, 0.0)]


def test_credits_scroll_tall_scrolls_then_eases(logic):
    length, keys, _ = logic.credits_scroll(4320, 1080, 0.5, speed=150, rise=120, hold=2, fade=10, fps=25)
    (f0, y0, i0), (f1, y1, i1), (f2, y2, i2) = keys
    assert (f0, i0, i1, i2) == (0, "LINEAR", "EASE_OUT", None)
    assert y0 == pytest.approx(-540 - 60) and y2 == pytest.approx(540)  # top at the top, then bottom at the bottom
    assert y1 == pytest.approx(480) and f1 == round(1080 / 75 * 25) and f2 == f1 + 40
    assert length == f2 + 50 + 10
    # the linear run and the ease-out start at the same speed
    assert (y1 - y0) / f1 == pytest.approx(2 * (y2 - y1) / (f2 - f1), rel=0.02)
    with pytest.raises(ValueError):
        logic.credits_scroll(100, 100, 1, speed=0, rise=0, hold=0, fade=0, fps=25)


def test_credits_scroll_without_rise_or_fade(logic):
    length, keys, alpha = logic.credits_scroll(500, 1080, 1, speed=150, rise=0, hold=1, fade=0, fps=25)
    assert keys == [] and alpha == [] and length == 25


def test_credits_pages_turn_through_the_empty_card(logic):
    pages, card = logic.credits_pages(3, 100, 0.5, speed=150, rise=120, fade=20, fps=25)
    assert [(p["start"], p["end"]) for p in pages] == [(0, 100), (100, 200), (200, 300)]
    assert pages[0]["alpha"] == [(0, 0.0), (20, 1.0), (90, 1.0), (100, 0.0)]  # in, then out to the card
    assert pages[0]["offset"] == [(0, -60.0, "EASE_OUT"), (40, 0.0, None)]
    assert pages[1]["alpha"] == [(100, 0.0), (110, 1.0), (190, 1.0), (200, 0.0)] and pages[1]["offset"] == []
    assert pages[2]["alpha"] == [(200, 0.0), (210, 1.0), (280, 1.0), (300, 0.0)]
    assert card == {"start": 40, "end": 280}  # from the end of the rise until the last page fades
    one, none = logic.credits_pages(1, 100, 1, speed=150, rise=0, fade=10, fps=25)
    assert none is None and one == [
        {"start": 0, "end": 100, "alpha": [(0, 0.0), (10, 1.0), (90, 1.0), (100, 0.0)], "offset": []}
    ]
    with pytest.raises(ValueError):
        logic.credits_pages(0, 100, 1, speed=150, rise=0, fade=0, fps=25)


def test_qr_pixels_rows_from_the_bottom(logic):
    px = logic.qr_pixels([(1, 0), (0, 0)])  # dark top left
    assert len(px) == 16
    assert px[8:12] == [0.0, 0.0, 0.0, 1.0] and px[0:4] == [1.0, 1.0, 1.0, 1.0]


def test_free_channel(logic):
    used = [(2, 1, 100), (3, 50, 80)]
    assert logic.free_channel(used, 10, 20) == 3
    assert logic.free_channel(used, 60, 70) == 4
    assert logic.free_channel(used, 100, 120) == 2
    assert logic.free_channel(used, 10, 20, span=2) == 3 and logic.free_channel(used, 60, 70, span=2) == 4
    assert logic.free_channel([(3, 0, 10)], 0, 10, span=2) == 4


def test_span(logic):
    assert logic.span([(3, 10, 50), (2, 12, 60)]) == (2, 10, 60)
    with pytest.raises(ValueError):
        logic.span([])


def test_episode_id_and_thumbnail_names(logic):
    assert logic.episode_id("/home/x/Videos/s03e11/edit v2.blend") == "S03E11"
    assert logic.episode_id("/x/s03e11/S03E12 edit.blend") == "S03E12"  # the last one counts
    assert logic.episode_id("/x/pr01 cut.blend") == "PR01"
    assert logic.episode_id("/x/cs03e11x.blend") is None and logic.episode_id("") is None
    assert logic.thumbnail_stem("S03E11", "BAC Thumbnail") == "s03e11 thumb"
    assert logic.thumbnail_stem("S03E11", "BAC Thumbnail B") == "s03e11 thumb B"
    assert logic.thumbnail_stem(None, "BAC Thumbnail.001") == "thumb"


def test_export_attempts_fall_in_quality_then_size(logic):
    plan = logic.export_attempts(3840)
    assert plan[0] == (3840, 90) and plan[-1] == (1280, 60)
    assert all(w1 >= w2 for (w1, _), (w2, _) in zip(plan, plan[1:], strict=False))
    assert all(w >= 1280 for w, _ in plan) and len(set(plan)) == len(plan)
    assert {w for w, _ in logic.export_attempts(1280)} == {1280}


def test_stinger_files_and_levels(logic, tmp_path):
    music, transition = logic.stinger_files(tmp_path, 100, "5", False)
    assert music == tmp_path / "100f-Unsponsored/Track-5/Stems/BAC-T5-100f-Music.wav"
    assert transition == tmp_path / "100f-Unsponsored/Track-5/Stems/BAC-T5-100f-Transition.wav"
    music, transition = logic.stinger_files(tmp_path, 160, "8", True)  # nearest: the sponsored one
    assert music == tmp_path / "165f-Sponsored/Track-8/Alternate/BAC-T8-165f-Clean-Music.wav"
    assert transition.name == "BAC-T8-165f-Transition.wav"
    assert logic.stinger_frames(112) == 100 and logic.stinger_frames(140) == 165
    assert logic.db_to_gain(0) == 1 and abs(logic.db_to_gain(-6) - 0.501) < 1e-3

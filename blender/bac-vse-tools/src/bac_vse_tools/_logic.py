# SPDX-License-Identifier: MIT
"""The parts of bac-vse-tools that do not need Blender: file lists, frame maths, the proxy wait, the trim plan.

Everything in here is a plain function or a small class over plain values,
so it is tested with pytest on any Python. The Blender modules call these
and keep only the ``bpy`` plumbing for themselves.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "STINGER_LENGTHS",
    "stinger_frames",
    "stinger_files",
    "db_to_gain",
    "VIDEO_EXTENSIONS",
    "AUDIO_EXTENSIONS",
    "media_kind",
    "natural_key",
    "list_media",
    "min_frames",
    "fps_settings",
    "autosave_name",
    "proxy_artifact",
    "ProxyWait",
    "TrimAction",
    "trim_plan",
    "count_actions",
    "ASSET_SIZE",
    "latest_versions",
    "is_asset_scene",
    "cursor_to_asset",
    "window_in_edit",
    "cover_fit",
    "credits_scroll",
    "credits_pages",
    "qr_pixels",
    "free_channel",
    "span",
    "episode_id",
    "thumbnail_stem",
    "export_attempts",
]

VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".mxf", ".mkv", ".avi", ".mpg", ".mpeg", ".m4v", ".webm", ".wmv"})
AUDIO_EXTENSIONS = frozenset({".wav", ".mp3", ".aac", ".flac", ".aiff", ".aif", ".ogg", ".m4a", ".opus"})


# -- bulk import ----------------------------------------------------------------


def media_kind(path: Path) -> str | None:
    """``"video"``, ``"audio"`` or ``None`` by extension, case-insensitive."""
    suffix = path.suffix.lower()
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    if suffix in AUDIO_EXTENSIONS:
        return "audio"
    return None


def natural_key(name: str) -> tuple:
    """Sort key that orders ``clip2`` before ``clip10``, case-insensitively."""
    return tuple(int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", name)) + (name,)


def list_media(folder: Path) -> list[Path]:
    """The video and audio files of ``folder`` (one level) in natural name order (``clip2`` before ``clip10``).

    Hidden files are left out, as are files whose extension is not in the two sets.
    """
    files = [p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".") and media_kind(p)]
    return sorted(files, key=lambda p: natural_key(p.name))


def min_frames(seconds: float, fps: float) -> int:
    """The shortest strip length kept, in frames; ``0`` when the filter is off."""
    if seconds <= 0:
        return 0
    return max(1, round(seconds * fps))


def fps_settings(clip_fps: float) -> tuple[int, float]:
    """Blender's ``(render.fps, render.fps_base)`` pair for a clip's frame rate.

    Blender stores a rate as an integer over a base: 25 → (25, 1.0),
    29.97 → (30, 1.001), 23.976 → (24, 1.001).
    """
    if clip_fps <= 0:
        raise ValueError("frame rate must be positive")
    whole = max(1, round(clip_fps))
    base = whole / clip_fps
    if abs(base - 1.0) < 1e-6:
        base = 1.0
    return whole, round(base, 6)


def autosave_name(blend_path: str, index: int, total: int) -> str:
    """``<blend stem>_import_0007_of_0120.blend``; an unsaved file is called ``unsaved``."""
    stem = Path(blend_path).stem if blend_path else "unsaved"
    return f"{stem}_import_{index:04d}_of_{total:04d}.blend"


# -- sequential proxies ---------------------------------------------------------


def proxy_artifact(
    source_path: str,
    size: int,
    *,
    storage: str = "PER_STRIP",
    project_dir: str = "",
    custom_dir: str = "",
    use_custom_dir: bool = False,
) -> Path:
    """Where Blender writes the proxy movie for ``source_path`` at ``size`` percent.

    Blender names the folder after the source *file* (``clip.mp4``), not the
    strip: ``<dir>/BL_proxy/clip.mp4/proxy_25.avi`` beside the source by
    default, ``<custom dir>/clip.mp4/proxy_25.avi`` for a strip with its own
    proxy directory, and ``<project proxy dir>/clip.mp4/proxy_25.avi`` when
    the sequencer keeps every proxy in one place – with ``project_dir`` the
    caller's resolution of the sequencer's directory, ``//BL_proxy`` beside
    the ``.blend`` when that setting is empty, as Blender resolves it. All
    paths are expected absolute already (``bpy.path.abspath`` is the
    caller's job).
    """
    source = Path(source_path)
    if storage == "PROJECT":
        if not project_dir:
            raise ValueError("project storage needs the resolved project proxy directory")
        root = Path(project_dir)
    elif use_custom_dir and custom_dir:
        root = Path(custom_dir)
    else:
        root = source.parent / "BL_proxy"
    return root / source.name / f"proxy_{int(size)}.avi"


@dataclass(slots=True)
class ProxyWait:
    """The wait for one proxy build, driven by the file's modification time.

    Blender exposes no status for the proxy job to Python, so the file is
    watched: the build counts as done once the proxy exists, has changed
    since the build was triggered (a proxy left over from an earlier build
    does not count), and has then stayed unchanged for ``stable_time``
    seconds – a margin only, since Blender writes ``proxy_25_part.avi`` and
    renames it when complete. ``timeout`` applies to the whole wait, whether
    the file has appeared or not, and ``started`` is the moment the build
    was triggered.
    """

    started: float
    before_mtime: float | None
    stable_time: float
    timeout: float
    last_mtime: float | None = None
    stable_since: float | None = None

    def observe(self, now: float, mtime: float | None) -> str:
        """``"waiting"``, ``"done"`` or ``"timeout"`` for the proxy file's state at ``now``."""
        if now - self.started > self.timeout:
            return "timeout"
        if mtime is None or mtime == self.before_mtime:
            return "waiting"
        if mtime != self.last_mtime:
            self.last_mtime = mtime
            self.stable_since = now
            return "waiting"
        if self.stable_since is not None and now - self.stable_since >= self.stable_time:
            return "done"
        return "waiting"


# -- separate meta --------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TrimAction:
    name: str
    action: str
    """``keep`` (inside the meta's range already), ``clip`` (one or both ends move) or ``remove`` (entirely outside)."""
    start: int
    end: int


def trim_plan(meta_start: int, meta_end: int, children: Iterable[tuple[str, int, int]]) -> list[TrimAction]:
    """What separating a meta trimmed to ``[meta_start, meta_end)`` means for each child ``(name, start, end)``.

    Ends are exclusive, as Blender's ``frame_final_end`` is. A child that
    lies entirely outside the range is removed; one that straddles an edge is
    clipped to it; the rest stay as they are.
    """
    plan: list[TrimAction] = []
    for name, start, end in children:
        if end <= meta_start or start >= meta_end:
            plan.append(TrimAction(name, "remove", start, end))
            continue
        new_start, new_end = max(start, meta_start), min(end, meta_end)
        action = "clip" if (new_start, new_end) != (start, end) else "keep"
        plan.append(TrimAction(name, action, new_start, new_end))
    return plan


def count_actions(plans: Sequence[TrimAction]) -> dict[str, int]:
    counts = {"keep": 0, "clip": 0, "remove": 0}
    for item in plans:
        counts[item.action] += 1
    return counts


# -- BAC assets: the library, QR codes, the pointer, Markdown cards -----------------------
# Assets are drawn for 3840 x 2160; the edit may be smaller.

ASSET_SIZE = (3840, 2160)
_VERSIONED = re.compile(r"^(?P<stem>.+?)-v(?P<v>\d+)r(?P<r>\d+)$")
_HELPER_SCENES = (" Preview", " Earth", " Sky")


def latest_versions(paths) -> list:
    """Of several revisions of one file in one folder (``name-v0r5.blend``, ``name-v0r6.blend``), the newest."""
    best: dict = {}
    for path in paths:
        match = _VERSIONED.match(path.stem)
        key = (path.parent, match.group("stem") if match else path.stem)
        rank = (int(match.group("v")), int(match.group("r"))) if match else (-1, -1)
        if key not in best or rank > best[key][0]:
            best[key] = (rank, path)
    return sorted(path for _, path in best.values())


def is_asset_scene(name: str) -> bool:
    """A scene meant for the edit: ``BAC …``, but not the previews and the intro's Earth and sky."""
    return name.startswith("BAC ") and not name.endswith(_HELPER_SCENES)


def appended_scene(name: str, new_names) -> str | None:
    """Of the scenes an append brought in, the one asked for: ``name`` or ``name.001``. Appending the intro
    also brings ``BAC Intro Earth`` and ``BAC Intro Sky``, which sort first once all three get a suffix."""
    pattern = re.compile(re.escape(name) + r"(\.\d{3,})?")
    return next((n for n in new_names if pattern.fullmatch(n)), None)


# Assets that are rendered, not live: a file with a ``render/`` folder beside it (the intro, which renders
# with Cycles through its own compositor) goes into the edit as its rendered frames. As a scene strip it
# would preview as grey shapes in Solid shading and render for minutes a frame in Rendered.

_FRAME = re.compile(r"^(?P<prefix>.*?)(?P<number>\d{3,})\.(?P<ext>png|exr|jpe?g|tiff?|webp)$", re.IGNORECASE)


def is_rendered_asset(blend: Path) -> bool:
    return (Path(blend).parent / "render").is_dir()


def frame_files(folder: Path) -> list[Path]:
    """The image sequence of a folder: the files ``<prefix><number>.<ext>`` of its largest prefix, in order."""
    groups: dict = {}
    for path in Path(folder).iterdir():
        match = _FRAME.match(path.name)
        if match and path.is_file():
            groups.setdefault((match.group("prefix"), match.group("ext").lower()), []).append(
                (int(match.group("number")), path)
            )
    if not groups:
        return []
    return [path for _, path in sorted(max(groups.values(), key=len))]


def render_folders(blend: Path) -> list[tuple[Path, str, tuple[int, int], bool]]:
    """Rendered frames of an asset file: ``render/<name>-v<V>r<R>[-<variant>]/`` beside ``<prefix><name>-v…blend``
    (``render/intro-v3r13-sponsored/`` for ``bac-intro-v3r13.blend``). Each as (folder, variant, (V, R),
    whether it is of this file's revision); this revision first, then newer before older, plain before variants."""
    blend = Path(blend)
    match = _VERSIONED.match(blend.stem)
    stem = match.group("stem") if match else blend.stem
    own = (int(match.group("v")), int(match.group("r"))) if match else None
    short = stem.removeprefix("bac-")
    pattern = re.compile(rf"^{re.escape(short)}-v(\d+)r(\d+)(?:-(.+))?$")
    found = []
    root = blend.parent / "render"
    for folder in root.iterdir() if root.is_dir() else ():
        hit = pattern.match(folder.name)
        if hit and folder.is_dir() and frame_files(folder):
            rank = (int(hit.group(1)), int(hit.group(2)))
            found.append((folder, hit.group(3) or "", rank, rank == own))
    return sorted(found, key=lambda f: (not f[3], [-n for n in f[2]], f[1] != "", f[1]))


def rendered_strip_name(scene_name: str, variant: str) -> str:
    """``BAC Intro`` for the plain render, ``BAC Intro Sponsored`` for ``…-sponsored``."""
    words = " ".join(w.capitalize() for w in re.split(r"[-_ ]+", variant) if w)
    return f"{scene_name} {words}".strip()


def cursor_to_asset(cursor, edit_size, asset_size=ASSET_SIZE) -> tuple[float, float]:
    """The sequencer's 2D cursor (pixels from the middle of the edit) in asset pixels from the bottom left.
    Values within ±1 are taken as preview units (fractions of the edit's size)."""
    cx, cy = cursor
    ew, eh = edit_size
    if abs(cx) <= 1 and abs(cy) <= 1:
        cx, cy = cx * ew, cy * eh
    return (cx / ew + 0.5) * asset_size[0], (cy / eh + 0.5) * asset_size[1]


def window_in_edit(window, edit_size, asset_size=ASSET_SIZE) -> tuple[float, float, float, float]:
    """A window (x, y, width, height in asset pixels, top left origin) as the sequencer places strips:
    offset of its middle from the edit's middle (y up), and its size, in edit pixels."""
    x, y, w, h = window
    sx, sy = edit_size[0] / asset_size[0], edit_size[1] / asset_size[1]
    return (x + w / 2) * sx - edit_size[0] / 2, edit_size[1] / 2 - (y + h / 2) * sy, w * sx, h * sy


def cover_fit(source_size, box_size) -> tuple[float, tuple[int, int, int, int]]:
    """Scale that fills the box with the source, and the crop that trims the overflow, per side in source
    pixels: (left, right, bottom, top)."""
    sw, sh = source_size
    bw, bh = box_size
    if min(sw, sh, bw, bh) <= 0:
        raise ValueError("sizes must be positive")
    scale = max(bw / sw, bh / sh)
    cx = max(0.0, (sw - bw / scale) / 2)
    cy = max(0.0, (sh - bh / scale) / 2)
    return scale, (round(cx), round(cx), round(cy), round(cy))


def _ease_frames(rise: float, speed: float, fps: float) -> int:
    """Frames of a quadratic ease-out over ``rise`` that starts at ``speed``: it lasts 2 * rise / speed."""
    return max(1, round(2 * rise / speed * fps)) if rise > 0 else 0


def _fades(length: int, fade: int, fade_in: bool = True, fade_out: bool = True) -> list[tuple[int, float]]:
    keys = []
    if fade and fade_in:
        keys += [(0, 0.0), (fade, 1.0)]
    if fade and fade_out:
        keys += [(length - fade, 1.0), (length, 0.0)]
    return keys


def credits_scroll(
    image_height: int,
    edit_height: int,
    scale: float,
    *,
    speed: float,
    rise: float,
    hold: float,
    fade: int,
    fps: float,
) -> tuple[int, list[tuple[int, float, str | None]], list[tuple[int, float]]]:
    """The credits column. It comes in ``rise`` below its place, moving up at ``speed`` while it fades in,
    scrolls on at that speed while it is taller than the frame, eases to a stop over the last ``rise``,
    holds for ``hold`` seconds and fades out. ``speed`` and ``rise`` in pixels of the 3840 x 2160 asset.

    Returns the length in frames, the offset keys (frame, y, interpolation of the segment that follows:
    "LINEAR", "EASE_OUT" or None) and the alpha keys (frame, alpha); y in edit pixels from the middle,
    frames from 0."""
    if speed <= 0 or fps <= 0:
        raise ValueError("speed and fps must be positive")
    h, r, v = image_height * scale, max(0.0, rise) * scale, speed * scale
    ease = _ease_frames(r, v, fps)
    if h <= edit_height:  # fits: centered
        keys = [(0, -r, "EASE_OUT"), (ease, 0.0, None)] if ease else []
    else:
        top, bottom = (edit_height - h) / 2, (h - edit_height) / 2
        run = max(1, round((bottom - top) / v * fps))
        keys = [(0, top - r, "LINEAR"), (run, bottom - r, "EASE_OUT" if ease else None)]
        if ease:
            keys.append((run + ease, bottom, None))
    moving = keys[-1][0] if keys else 0
    length = max(1, moving + round(max(0.0, hold) * fps) + fade)
    return length, keys, _fades(length, fade)


def credits_pages(
    count: int,
    page_frames: int,
    scale: float,
    *,
    speed: float,
    rise: float,
    fade: int,
    fps: float,
) -> tuple[list[dict], dict | None]:
    """The half-frame credits. The first page rises in like the column and fades in over ``fade`` frames;
    at each turn the page fades out to the empty card and the next fades in on it, half of ``fade`` each
    way; the last page fades out over ``fade``. The empty card sits on the channel below from the end of
    the rise until the last page fades, so the card itself never dims mid-way.

    Returns the pages (start and end in frames from 0, alpha keys, offset keys as in ``credits_scroll``)
    and the empty card's start and end, or None for a single page."""
    if count < 1 or page_frames < 1:
        raise ValueError("need at least one page of at least one frame")
    if speed <= 0 or fps <= 0:
        raise ValueError("speed and fps must be positive")
    fade = max(0, min(fade, page_frames // 2))
    half = fade // 2
    r = max(0.0, rise) * scale
    ease = _ease_frames(r, speed * scale, fps)
    end = count * page_frames
    pages = []
    for k in range(count):
        start, stop = k * page_frames, (k + 1) * page_frames
        alpha = []
        if k == 0 and fade:
            alpha += [(start, 0.0), (start + fade, 1.0)]
        elif k and half:
            alpha += [(start, 0.0), (start + half, 1.0)]
        if k == count - 1 and fade:
            alpha += [(end - fade, 1.0), (end, 0.0)]
        elif k < count - 1 and half:
            alpha += [(stop - half, 1.0), (stop, 0.0)]
        offset = [(0, -r, "EASE_OUT"), (ease, 0.0, None)] if k == 0 and ease else []
        pages.append({"start": start, "end": stop, "alpha": alpha, "offset": offset})
    card = None if count == 1 else {"start": min(ease, page_frames - half), "end": end - fade}
    return pages, card


def qr_pixels(matrix) -> list[float]:
    """RGBA floats for an image with one pixel per module: dark modules black, rows from the bottom
    (Blender's order). ``matrix``: rows from the top, truthy = dark."""
    return [
        c for row in reversed(list(matrix)) for v in row for c in ((0.0, 0.0, 0.0, 1.0) if v else (1.0, 1.0, 1.0, 1.0))
    ]


def free_channel(occupied, start: int, end: int, lowest: int = 2, span: int = 1) -> int:
    """The lowest channel from ``lowest`` up with nothing in [start, end) on it and the ``span`` - 1
    channels above. ``occupied``: (channel, start, end)."""
    channel = lowest
    while any(channel <= c < channel + span and s < end and start < e for c, s, e in occupied):
        channel += 1
    return channel


def span(placed) -> tuple[int, int, int]:
    """The lowest channel, first frame and end of strips given as (channel, start, end)."""
    placed = list(placed)
    if not placed:
        raise ValueError("no strips")
    return min(c for c, _, _ in placed), min(s for _, s, _ in placed), max(e for _, _, e in placed)


def episode_id(path: str) -> str | None:
    """The episode in a path, in capitals: the last sNNeNN (or prNN) in the file name or its folders."""
    found = re.findall(r"(?<![a-z0-9])(s\d{2}e\d{2}|pr\d{2})(?![0-9])", str(path).lower())
    return found[-1].upper() if found else None


def thumbnail_stem(episode: str | None, strip_name: str, group: str = "BAC Thumbnail") -> str:
    """The exported files' name without extension: "s03e11 thumb", and "s03e11 thumb B" for a strip
    named "BAC Thumbnail B" (A/B variants). Without an episode: "thumb"."""
    variant = strip_name.replace(group, "").strip(" .-_")
    variant = re.sub(r"^\d{3}$", "", variant)  # Blender's .001 of a copied strip is not a variant name
    return " ".join(part for part in ((episode or "").lower(), "thumb", variant) if part)


def export_attempts(width: int) -> list[tuple[int, int]]:
    """(width, JPEG quality) to try in turn for a file under a size limit: full size at falling
    quality first, then smaller pictures. Widths never go below 1280 or above the edit's."""
    plan = [(1.0, 90), (1.0, 82), (1.0, 74), (2 / 3, 88), (2 / 3, 78), (0.5, 85), (0.5, 72), (1 / 3, 80), (1 / 3, 60)]
    out = []
    for share, quality in plan:
        w = min(width, max(1280, round(width * share / 2) * 2))
        if (w, quality) not in out and not any(w == ow and quality > oq for ow, oq in out):
            out.append((w, quality))
    return out


STINGER_LENGTHS = {100: "100f-Unsponsored", 165: "165f-Sponsored"}  # the intro's two versions


def stinger_frames(frames: int) -> int:
    """The stinger for an intro of this many frames: 100 (regular) or 165 (sponsored), whichever is nearer."""
    return min(STINGER_LENGTHS, key=lambda n: abs(n - frames))


def stinger_files(audio: Path, frames: int, track: str, clean: bool) -> tuple[Path, Path]:
    """Music and Transition stem of a stinger in the intro's ``audio`` folder (as delivered:
    ``100f-Unsponsored/Track-5/Stems/BAC-T5-100f-Music.wav``). ``clean``: the Music without dropouts."""
    frames = stinger_frames(frames)
    folder = Path(audio) / STINGER_LENGTHS[frames] / f"Track-{track}"
    stem = f"BAC-T{track}-{frames}f"
    music = folder / "Alternate" / f"{stem}-Clean-Music.wav" if clean else folder / "Stems" / f"{stem}-Music.wav"
    return music, folder / "Stems" / f"{stem}-Transition.wav"


def db_to_gain(db: float) -> float:
    """A level in dB as Blender's volume (an amplitude factor): 0 dB is 1, -6 dB about 0.5."""
    return 10 ** (db / 20)

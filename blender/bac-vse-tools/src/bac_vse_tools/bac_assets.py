# SPDX-License-Identifier: MIT
"""BAC Assets: the devlog's graphics in the edit.

Adds scenes from the BAC asset library (lower thirds, callouts, the intro), makes the QR codes of
QR lower thirds, points a callout at the 2D cursor, renders a scene strip once into an image strip,
brings Markdown cards made by bac-md-card into the edit, frames the previous episode as a recap,
makes the video's thumbnail from a frame of the edit, and lays the intro's stinger under the intro.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import AddonPreferences, Operator, Panel

from . import _common
from . import _logic as logic
from .settings import settings_of

QR_INPUTS = ("QR URL", "QR Image", "QR Encoded URL")
POINTER_INPUTS = ("Pointer", "Pointer Position")
DEFAULT_LIBRARY = Path.home() / "bac" / "bac-ops" / "video"
RECAP_GROUP = "BAC Recap"  # the compositor node group in the library's bac-recap-v*.blend
THUMBNAIL_GROUP = "BAC Thumbnail"  # the one in bac-thumbnail-v*.blend
THUMBNAIL_FRAMES = 25
THUMBNAIL_LIMIT = 2_000_000  # bytes: YouTube takes thumbnails up to 2 MB
SOUND_TYPES = {"SOUND"}
STINGER_KEY = "bac_stinger"  # custom property on the stinger's sound strips: "music" or "transition"
STINGER_NAMES = {"music": "BAC Stinger Music", "transition": "BAC Stinger Transition"}
SKIP_DIRS = {"assets", "render", "reference", "generator", "bac-baked", "test"}  # test: edits, not assets
FRAMES, UNRENDERED = "frames", "unrendered"  # kinds of asset besides a scene; see asset_items
# Engines a scene strip can afford: it is rendered again for every frame of the preview and the export
LIVE_ENGINES = {"BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "BLENDER_WORKBENCH"}


# -- preferences ----------------------------------------------------------------------------


class BacVseToolsPreferences(AddonPreferences):
    bl_idname = __package__

    library: StringProperty(
        name="Asset Library",
        description="Folder with the BAC asset .blend files, one level of subfolders deep (bac-ops/video)",
        subtype="DIR_PATH",
        default=str(DEFAULT_LIBRARY) if DEFAULT_LIBRARY.is_dir() else "",
    )
    md_command: StringProperty(
        name="bac-md-card Command",
        description="How to start bac-md-card; give the full path if it is not on the PATH",
        default="bac-md-card",
    )

    def draw(self, context):
        col = self.layout.column()
        col.prop(self, "library")
        col.prop(self, "md_command")


def preferences(context):
    addon = context.preferences.addons.get(__package__)
    return addon.preferences if addon else None


# -- helpers ----------------------------------------------------------------------------------


def node_inputs(mod) -> dict:
    """Name to identifier of a Geometry Nodes modifier's inputs."""
    group = mod.node_group
    if group is None:
        return {}
    return {i.name: i.identifier for i in group.interface.items_tree if i.item_type == "SOCKET" and i.in_out == "INPUT"}


def get_input(mod, ident):
    props = getattr(mod, "properties", None)
    return getattr(props.inputs, ident).value if props is not None else mod[ident]


def set_input(mod, ident, value) -> None:
    props = getattr(mod, "properties", None)  # 5.x; 4.x keeps the values as ID properties
    if props is not None:
        getattr(props.inputs, ident).value = value
    else:
        mod[ident] = value


def modifiers_with(objects, names):
    for ob in objects:
        for mod in ob.modifiers:
            if mod.type == "NODES":
                ids = node_inputs(mod)
                if all(n in ids for n in names):
                    yield ob, mod, ids


def edit_size(scene) -> tuple[int, int]:
    return scene.render.resolution_x, scene.render.resolution_y


def image_width(path: Path) -> int:
    """The width of an image file in pixels; 0 when Blender cannot read it."""
    try:
        image = bpy.data.images.load(str(path), check_existing=False)
    except RuntimeError:
        return 0
    try:
        return int(image.size[0])
    finally:
        bpy.data.images.remove(image)


def occupied(seqed):
    return [(s.channel, s.frame_final_start, s.frame_final_end) for s in _common.strips(seqed)]


def set_length(strip, frames: int) -> None:
    strip.frame_final_end = strip.frame_final_start + max(1, int(frames))


def keyframes(strip, path, points, linear=False, owner=None) -> None:
    """Key ``path`` of ``owner`` (default: the strip) at (frame, value) points, or at (frame, value,
    interpolation) points: "LINEAR", "EASE_OUT" (quadratic) or None (Bezier) for the segment that follows."""
    owner = owner or strip
    prefs = bpy.context.preferences.edit
    old = prefs.keyframe_new_interpolation_type
    prefs.keyframe_new_interpolation_type = "LINEAR" if linear else "BEZIER"
    try:
        for frame, value, *_ in points:
            setattr(owner, path, value)
            owner.keyframe_insert(path, frame=frame)
    finally:
        prefs.keyframe_new_interpolation_type = old
    modes = {frame: mode[0] for frame, _, *mode in points if mode and mode[0]}
    curve = fcurve(owner, path) if modes else None
    for point in curve.keyframe_points if curve else ():
        mode = modes.get(round(point.co.x))
        if mode == "EASE_OUT":
            point.interpolation, point.easing = "QUAD", "EASE_OUT"
        elif mode:
            point.interpolation = mode


def fcurve(owner, path):
    """The F-curve that animates ``path`` of ``owner`` (an ID or a struct inside one); 4.2 to 5.x."""
    id_data = owner.id_data
    anim = id_data.animation_data
    action = anim.action if anim else None
    if action is None:
        return None
    full = owner.path_from_id(path)
    slot = getattr(anim, "action_slot", None)
    if slot is not None:  # 4.4 and later: layered actions
        from bpy_extras.anim_utils import action_get_channelbag_for_slot

        bag = action_get_channelbag_for_slot(action, slot)
        return bag.fcurves.find(full) if bag else None
    return action.fcurves.find(full)


def qr_image(url: str):
    """One pixel per module, packed into the file."""
    import segno

    rows = segno.make(url, error="m", micro=False).matrix
    n = len(rows)
    name = f"BAC QR {url}"
    img = bpy.data.images.get(name) or bpy.data.images.new(name, n, n, alpha=False)
    if tuple(img.size) != (n, n):
        img.scale(n, n)
    img.colorspace_settings.name = "Non-Color"  # before the pixels: changing it resets a generated image
    img.pixels.foreach_set(logic.qr_pixels(rows))
    img["bac_qr_url"] = url
    img.update()  # without it pack() keeps nothing
    img.pack()
    return img


def preview_cursor(context):
    """The 2D cursor of the sequencer's preview, wherever the preview is on the screen."""
    spaces = [context.space_data] + [a.spaces.active for a in context.screen.areas if a.type == "SEQUENCE_EDITOR"]
    for space in spaces:
        if space and space.type == "SEQUENCE_EDITOR" and space.view_type in {"PREVIEW", "SEQUENCER_PREVIEW"}:
            return tuple(space.cursor_location)
    return None


# -- the library ----------------------------------------------------------------------------

_items_cache: list = []


def slow_scene_strips(scene) -> list:
    """Unmuted scene strips whose scene renders with another engine than EEVEE (Cycles: minutes a frame)."""
    seqed = scene.sequence_editor
    return [
        s
        for s in (_common.all_strips(seqed) if seqed else ())
        if s.type == "SCENE" and s.scene and not s.mute and s.scene.render.engine not in LIVE_ENGINES
    ]


def rendered_preview(scene) -> str:
    """Scene strips preview in Solid shading in a new file: flat grey shapes, no materials or text. The
    assets need Rendered, which renders each strip's scene as the export does. Returns a note for the
    report: empty when it was Rendered already. Left alone while the edit holds a Cycles scene strip,
    which Rendered would render for minutes at every step of the playhead."""
    r = scene.render
    if getattr(r, "sequencer_gl_preview", "RENDERED") == "RENDERED":
        return ""
    slow = slow_scene_strips(scene)
    if slow:
        return (
            f" – the preview stays in Solid (grey shapes): mute or remove '{slow[0].name}' first, "
            "it renders with Cycles; then set Scene Strip Display to Rendered"
        )
    r.sequencer_gl_preview = "RENDERED"
    return " – scene strips now preview Rendered"


def library_blends(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    found = list(folder.glob("*.blend"))
    for sub in sorted(p for p in folder.iterdir() if p.is_dir() and p.name not in SKIP_DIRS):
        found += list(sub.glob("*.blend"))
    return logic.latest_versions(found)


def library_folder(context) -> Path:
    """The extension's preference, else ``BAC_ASSET_LIBRARY`` from the environment, else ~/bac/bac-ops/video."""
    prefs = preferences(context)
    if prefs and prefs.library:
        return Path(bpy.path.abspath(prefs.library))
    return Path(os.environ.get("BAC_ASSET_LIBRARY", DEFAULT_LIBRARY))


def asset_items(self, context):
    """Enum items for the newest revision of each file in the library. A live asset gives ``path::scene``
    for each of its scenes. A rendered one (a ``render/`` folder beside it: the intro) gives
    ``frames::folder::name`` for each set of rendered frames, and ``unrendered::path::scene`` while
    this revision has none."""
    items = []
    current = Path(bpy.data.filepath).resolve() if bpy.data.filepath else None
    for path in library_blends(library_folder(context)):
        if current and path.resolve() == current:
            continue  # the open file: Blender cannot load from it
        try:
            with bpy.data.libraries.load(str(path), link=False) as (data_from, _):
                names = [n for n in data_from.scenes if logic.is_asset_scene(n)]
        except (OSError, ValueError):
            continue
        if not logic.is_rendered_asset(path):
            for name in names:
                items.append((f"{path}::{name}", name, f"{path.name}: {name}"))
            continue
        base = names[0] if names else path.stem
        folders = logic.render_folders(path)
        if not any(own for *_, own in folders):
            items.append(
                (
                    f"{UNRENDERED}::{path}::{base}",
                    f"{base} – not rendered yet",
                    f"{path.name}: render the scene {base} in that file, then add it here",
                )
            )
        for folder, variant, (v, r), own in folders:
            count = len(logic.frame_files(folder))
            label = logic.rendered_strip_name(base, variant)
            note = f"{count} frames" if own else f"{count} frames, older v{v}r{r}"
            items.append((f"{FRAMES}::{folder}::{label}", f"{label} – {note}", f"Rendered frames in {folder}"))
    _items_cache[:] = items or [("", "No assets found", "Set the asset library in the extension's preferences")]
    return _items_cache


# -- operators --------------------------------------------------------------------------------


class BAC_OT_vse_add_asset(Operator):
    """An asset from the BAC library into the edit"""

    bl_description = (
        "Add an asset from the BAC asset library at the current frame: a lower third or callout as a "
        "scene strip, the intro as its rendered frames"
    )
    bl_idname = "sequencer.bac_add_asset"
    bl_label = "Add BAC Asset"
    bl_options = {"REGISTER", "UNDO"}

    asset: EnumProperty(
        name="Asset", description="A scene or rendered frames from the asset library", items=asset_items
    )

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=420)

    def execute(self, context):
        if not self.asset:
            self.report({"WARNING"}, "No asset chosen; set the asset library in the extension's preferences")
            return {"CANCELLED"}
        kind, _, rest = self.asset.partition("::")
        if kind == UNRENDERED:
            path, _, name = rest.partition("::")
            self.report(
                {"ERROR"},
                f"{name} is not rendered yet: open {Path(path).name}, render the scene {name} "
                "(Render > Render Animation), then add it here again – it comes in as its frames",
            )
            return {"CANCELLED"}
        if kind == FRAMES:
            folder, _, name = rest.partition("::")
            return self.add_frames(context, Path(folder), name)
        return self.add_scene(context, *self.asset.partition("::")[::2])

    def add_frames(self, context, folder: Path, name: str):
        """Rendered frames as an image strip, scaled to the edit's width."""
        files = logic.frame_files(folder) if folder.is_dir() else []
        if not files:
            self.report({"ERROR"}, f"No frames in {folder}")
            return {"CANCELLED"}
        edit = _common.edit_scene(context)
        seqed = _common.ensure_sequence_editor(edit)
        start = edit.frame_current
        channel = logic.free_channel(occupied(seqed), start, start + len(files))
        strip = _common.strips(seqed).new_image(name, str(files[0]), channel, start, fit_method="ORIGINAL")
        for f in files[1:]:
            strip.elements.append(f.name)
        strip.blend_type = "ALPHA_OVER"
        width = image_width(files[0])
        if width:
            strip.transform.scale_x = strip.transform.scale_y = edit.render.resolution_x / width
        small = f", {width} px wide: a preview render" if width and width < logic.ASSET_SIZE[0] else ""
        note = "" if edit.view_settings.view_transform == "Standard" else " – set the view transform to Standard"
        self.report({"INFO"}, f"Added {name} ({len(files)} frames{small}) on channel {channel}{note}")
        return {"FINISHED"}

    def add_scene(self, context, path: str, name: str):
        before = set(bpy.data.scenes)
        bpy.ops.wm.append(
            filepath=f"{path}/Scene/{name}",
            directory=f"{path}/Scene/",
            filename=name,
            link=False,
            do_reuse_local_id=True,
            autoselect=False,
            active_collection=False,
        )
        new = [s for s in bpy.data.scenes if s not in before]
        added = logic.appended_scene(name, [s.name for s in new])
        if added is None:
            self.report({"ERROR"}, f"Could not append {name} from {path}")
            return {"CANCELLED"}
        asset = bpy.data.scenes[added]
        if asset.render.engine not in LIVE_ENGINES:
            engine = asset.render.engine.replace("_", " ").title()
            for scene in new:  # the scene and the ones its compositor brought along
                bpy.data.scenes.remove(scene)
            self.report(
                {"ERROR"},
                f"{name} renders with {engine}: too slow for a scene strip. Render it in {Path(path).name} "
                "and add the frames (Add > Image/Sequence)",
            )
            return {"CANCELLED"}
        edit = _common.edit_scene(context)
        seqed = _common.ensure_sequence_editor(edit)
        start = edit.frame_current
        length = asset.frame_end - asset.frame_start + 1
        channel = logic.free_channel(occupied(seqed), start, start + length)
        strip = _common.strips(seqed).new_scene(asset.name, asset, channel, start)
        strip.blend_type = "ALPHA_OVER"
        note = "" if edit.view_settings.view_transform == "Standard" else " – set the view transform to Standard"
        note += rendered_preview(edit)
        self.report({"INFO"}, f"Added {asset.name} on channel {channel}{note}")
        return {"FINISHED"}


class BAC_OT_vse_update_qr(Operator):
    """Make the QR codes of every lower third whose QR URL changed (all scenes of this file)"""

    bl_idname = "sequencer.bac_update_qr"
    bl_label = "Update QR Codes"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        try:
            import segno  # noqa: F401
        except ImportError:
            self.report({"ERROR"}, "segno is missing: reinstall BAC VSE Tools from its zip")
            return {"CANCELLED"}
        made = current = 0
        for ob, mod, ids in modifiers_with(bpy.data.objects, QR_INPUTS):
            url = get_input(mod, ids["QR URL"]).strip()
            if not url:
                continue
            if get_input(mod, ids["QR Encoded URL"]) == url and get_input(mod, ids["QR Image"]) is not None:
                current += 1
                continue
            set_input(mod, ids["QR Image"], qr_image(url))
            set_input(mod, ids["QR Encoded URL"], url)
            ob.update_tag()
            made += 1
        self.report({"INFO"}, f"QR codes: {made} made, {current} current")
        return {"FINISHED"}


class BAC_OT_vse_pointer_to_cursor(Operator):
    """Point the active callout strip's pointer at the 2D cursor of the preview (click there first)"""

    bl_idname = "sequencer.bac_pointer_to_cursor"
    bl_label = "Pointer to Cursor"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        seqed = _common.edit_scene(context).sequence_editor
        strip = seqed.active_strip if seqed else None
        if strip is None or strip.type != "SCENE" or strip.scene is None:
            self.report({"WARNING"}, "Select the callout's scene strip first")
            return {"CANCELLED"}
        cursor = preview_cursor(context)
        if cursor is None:
            self.report({"WARNING"}, "No sequencer preview open: the 2D cursor lives there")
            return {"CANCELLED"}
        hits = list(modifiers_with(strip.scene.objects, POINTER_INPUTS))
        if not hits:
            self.report({"WARNING"}, f"{strip.scene.name} has no pointer")
            return {"CANCELLED"}
        size = (strip.scene.render.resolution_x, strip.scene.render.resolution_y)
        x, y = logic.cursor_to_asset(cursor, edit_size(_common.edit_scene(context)), size)
        for ob, mod, ids in hits:
            set_input(mod, ids["Pointer"], True)
            set_input(mod, ids["Pointer Position"], (x, y))
            ob.update_tag()
        self.report({"INFO"}, f"Pointer at {x:.0f}, {y:.0f}")
        return {"FINISHED"}


class BAC_OT_vse_bake_strip(Operator):
    """Render scene strips once into image strips"""

    bl_description = (
        "Render the selected scene strips once into image sequences beside the file and swap them in "
        "(the scene strips are muted, not removed). Blender is busy while it renders"
    )

    bl_idname = "sequencer.bac_bake_strip"
    bl_label = "Bake to Image Strip"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        if not bpy.data.filepath:
            self.report({"WARNING"}, "Save the file first: the images go beside it, in bac-baked/")
            return {"CANCELLED"}
        seqed = _common.edit_scene(context).sequence_editor
        chosen = [s for s in _common.strips(seqed) if s.select and s.type == "SCENE" and s.scene] if seqed else []
        if not chosen:
            self.report({"WARNING"}, "Select one or more scene strips")
            return {"CANCELLED"}
        for strip in chosen:
            scene = strip.scene
            folder = Path(bpy.path.abspath("//bac-baked")) / bpy.path.clean_name(scene.name)
            folder.mkdir(parents=True, exist_ok=True)
            for old in folder.glob("*.png"):
                old.unlink()
            r = scene.render
            saved = (r.filepath, r.image_settings.file_format, r.image_settings.color_mode, r.film_transparent)
            r.filepath = str(folder / "frame_")
            r.image_settings.file_format, r.image_settings.color_mode, r.film_transparent = "PNG", "RGBA", True
            try:
                bpy.ops.render.render(animation=True, scene=scene.name)
            finally:
                r.filepath, r.image_settings.file_format, r.image_settings.color_mode, r.film_transparent = saved
            files = sorted(folder.glob("frame_*.png"))
            if not files:
                self.report({"ERROR"}, f"{scene.name}: nothing rendered")
                continue
            start = strip.frame_start
            channel = logic.free_channel(occupied(seqed), strip.frame_final_start, strip.frame_final_end)
            baked = _common.strips(seqed).new_image(
                f"{strip.name} (baked)", str(files[0]), channel, int(start), fit_method="ORIGINAL"
            )
            for f in files[1:]:
                baked.elements.append(f.name)
            baked.frame_offset_start, baked.frame_offset_end = strip.frame_offset_start, strip.frame_offset_end
            baked.blend_type = "ALPHA_OVER"
            scale = _common.edit_scene(context).render.resolution_x / scene.render.resolution_x
            baked.transform.scale_x = baked.transform.scale_y = scale
            strip.mute = True
        self.report({"INFO"}, f"Baked {len(chosen)} strip(s) into bac-baked/")
        return {"FINISHED"}


def md_card_command(command: str) -> list[str]:
    """The command as arguments. Blender started from the desktop does not get the shell's PATH, so a
    bare name that is not found there is looked up where ``uv tool install`` puts it, ~/.local/bin."""
    args = shlex.split(command) or ["bac-md-card"]
    if os.sep not in args[0] and shutil.which(args[0]) is None:
        local = Path.home() / ".local" / "bin" / args[0]
        if local.is_file():
            args[0] = str(local)
    return args


def run_md_card(command: str, source: Path, layout: str, theme: str) -> tuple[bool, str]:
    """bac-md-card on the host. In the Flatpak build of Blender it runs through flatpak-spawn."""
    if os.path.exists("/.flatpak-info"):
        args = [*(shlex.split(command) or ["bac-md-card"]), str(source), "--layout", layout, "--theme", theme]
        args = ["flatpak-spawn", "--host", "sh", "-lc", shlex.join(args)]
    else:
        args = [*md_card_command(command), str(source), "--layout", layout, "--theme", theme]
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    return done.returncode == 0, " ".join((done.stderr or done.stdout).split())


def motion_keys(strip, offsets, alphas, start: int) -> None:
    """Offset and alpha keys from ``_logic`` (frames from 0) onto a strip that starts at ``start``."""
    if offsets:
        keyframes(strip, "offset_y", [(start + f, y, mode) for f, y, mode in offsets], owner=strip.transform)
    if alphas:
        keyframes(strip, "blend_alpha", [(start + f, a) for f, a in alphas])


def card_dir(source: Path, layout: str, theme: str) -> Path:
    return source.with_name(f"{source.stem}.cards") / f"{layout}-{theme}"


class BAC_OT_vse_add_markdown(Operator):
    """Markdown cards into the edit"""

    bl_description = (
        "Render the Markdown file with bac-md-card and add its pages at the current frame "
        "(the credits rise in, and scroll or turn pages)"
    )

    bl_idname = "sequencer.bac_add_markdown"
    bl_label = "Add Markdown"
    bl_options = {"REGISTER", "UNDO"}

    render: BoolProperty(name="Render First", description="Run bac-md-card before adding", default=True)

    def execute(self, context):
        s = settings_of(context)
        source = Path(bpy.path.abspath(s.md_file))
        if not source.is_file():
            self.report({"WARNING"}, "Choose a Markdown file")
            return {"CANCELLED"}
        folder = card_dir(source, s.md_layout, s.md_theme)
        if self.render:
            prefs = preferences(context)
            ok, message = run_md_card(prefs.md_command if prefs else "bac-md-card", source, s.md_layout, s.md_theme)
            if not ok and not (folder / "card.json").is_file():
                cmd = shlex.join(["bac-md-card", str(source), "--layout", s.md_layout, "--theme", s.md_theme])
                self.report({"ERROR"}, f"bac-md-card did not run ({message[:200]}). In a terminal: {cmd}")
                return {"CANCELLED"}
            if not ok:
                self.report({"WARNING"}, "bac-md-card did not run; adding the pages rendered earlier")
        manifest_path = folder / "card.json"
        if not manifest_path.is_file():
            self.report({"ERROR"}, f"No pages in {folder}")
            return {"CANCELLED"}
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        edit = _common.edit_scene(context)
        seqed = _common.ensure_sequence_editor(edit)
        fps = _common.scene_fps(edit)
        ew, eh = edit_size(edit)
        scale = ew / manifest["size"][0]
        start = edit.frame_current
        fade = s.fade_frames
        added = []
        motion = manifest.get("motion") or ("credits-scroll" if manifest.get("scroll") else "pages")
        credits = dict(speed=s.scroll_speed, rise=s.rise, fade=s.credits_fade, fps=fps)
        if motion == "credits-scroll":
            length, offsets, alphas = logic.credits_scroll(
                manifest["page_size"][1], eh, scale, hold=s.page_seconds, **credits
            )
            channel = logic.free_channel(occupied(seqed), start, start + length)
            strip = _common.strips(seqed).new_image(
                source.stem, str(folder / manifest["pages"][0]), channel, start, fit_method="ORIGINAL"
            )
            set_length(strip, length)
            strip.transform.scale_x = strip.transform.scale_y = scale
            motion_keys(strip, offsets, alphas, start)
            added.append(strip)
        elif motion == "credits-pages":
            length = max(1, round(s.page_seconds * fps))
            plan, blank = logic.credits_pages(len(manifest["pages"]), length, scale, **credits)
            end = start + plan[-1]["end"]
            channel = logic.free_channel(occupied(seqed), start, end, span=2)  # the empty card, the pages
            if blank and manifest.get("card"):
                strip = _common.strips(seqed).new_image(
                    f"{source.stem} card",
                    str(folder / manifest["card"]),
                    channel,
                    start + blank["start"],
                    fit_method="ORIGINAL",
                )
                set_length(strip, blank["end"] - blank["start"])
                strip.transform.scale_x = strip.transform.scale_y = scale
                added.append(strip)
            for i, (name, p) in enumerate(zip(manifest["pages"], plan, strict=True)):
                strip = _common.strips(seqed).new_image(
                    f"{source.stem} {i + 1}",
                    str(folder / name),
                    channel + 1,
                    start + p["start"],
                    fit_method="ORIGINAL",
                )
                set_length(strip, p["end"] - p["start"])
                strip.transform.scale_x = strip.transform.scale_y = scale
                motion_keys(strip, p["offset"], p["alpha"], start)
                added.append(strip)
        else:
            length = max(1, round(s.page_seconds * fps))
            end = start + length * len(manifest["pages"])
            channel = logic.free_channel(occupied(seqed), start, end)
            for i, name in enumerate(manifest["pages"]):
                at = start + i * length
                strip = _common.strips(seqed).new_image(
                    f"{source.stem} {i + 1}", str(folder / name), channel, at, fit_method="ORIGINAL"
                )
                set_length(strip, length)
                strip.transform.scale_x = strip.transform.scale_y = scale
                added.append(strip)
            first, last = added[0], added[-1]
            if fade:
                keyframes(first, "blend_alpha", [(start, 0.0), (start + fade, 1.0)])
                keyframes(last, "blend_alpha", [(end - fade, 1.0), (end, 0.0)])
        for strip in added:
            strip.blend_type = "ALPHA_OVER"
            strip["bac_card"] = bpy.path.relpath(str(manifest_path)) if bpy.data.filepath else str(manifest_path)
        hint = " – put the video under it and use Fit to Window" if manifest.get("window") else ""
        self.report({"INFO"}, f"Added {len(added)} strip(s) on channel {added[0].channel}{hint}")
        return {"FINISHED"}


class BAC_OT_vse_fit_to_window(Operator):
    """Fit the selected video, image or scene strips into the window of the active Markdown strip, filling it"""

    bl_idname = "sequencer.bac_fit_to_window"
    bl_label = "Fit to Window"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        seqed = _common.edit_scene(context).sequence_editor
        card = seqed.active_strip if seqed else None
        path = card.get("bac_card") if card else None
        card_file = Path(bpy.path.abspath(path)) if path else None
        manifest = json.loads(card_file.read_text(encoding="utf-8")) if card_file and card_file.is_file() else None
        if not manifest or not manifest.get("window"):
            self.report({"WARNING"}, "Make a Markdown strip with a window (layout left or right) the active strip")
            return {"CANCELLED"}
        cx, cy, w, h = logic.window_in_edit(
            manifest["window"], edit_size(_common.edit_scene(context)), manifest["size"]
        )
        done = 0
        for strip in _common.strips(seqed):
            if not strip.select or strip == card or strip.type not in {"MOVIE", "IMAGE", "SCENE"}:
                continue
            if strip.type == "SCENE":
                size = (strip.scene.render.resolution_x, strip.scene.render.resolution_y) if strip.scene else None
            else:
                e = strip.elements[0] if len(strip.elements) else None
                size = (e.orig_width, e.orig_height) if e and e.orig_width else None
            if not size:
                continue
            scale, (left, right, bottom, top) = logic.cover_fit(size, (w, h))
            strip.transform.scale_x = strip.transform.scale_y = scale
            strip.transform.offset_x, strip.transform.offset_y = cx, cy
            strip.crop.min_x, strip.crop.max_x, strip.crop.min_y, strip.crop.max_y = left, right, bottom, top
            done += 1
        self.report({"INFO"}, f"Fitted {done} strip(s) into the window")
        return {"FINISHED"} if done else {"CANCELLED"}


def recap_supported() -> bool:
    """The recap needs the Compositor strip modifier with String to Image and Strip Info: Blender 5.2."""
    return all(
        hasattr(bpy.types, name)
        for name in (
            "SequencerCompositorModifierData",
            "CompositorNodeStringToImage",
            "CompositorNodeSequencerStripInfo",
        )
    )


def library_group(context, name: str, prefix: str):
    """A compositor node group by name: the one in this file, else appended from the newest
    ``<prefix>*.blend`` in the asset library."""
    group = bpy.data.node_groups.get(name)
    if group is not None:
        return group
    current = Path(bpy.data.filepath).resolve() if bpy.data.filepath else None
    for path in library_blends(library_folder(context)):
        if not path.stem.startswith(prefix) or (current and path.resolve() == current):
            continue
        try:
            with bpy.data.libraries.load(str(path), link=False) as (data_from, data_to):
                if name in data_from.node_groups:
                    data_to.node_groups = [name]
        except (OSError, ValueError):
            continue
        group = bpy.data.node_groups.get(name)
        if group is not None:
            return group
    return None


def recap_group(context):
    return library_group(context, RECAP_GROUP, "bac-recap")


def has_group(strip, name: str) -> bool:
    return any(
        m.type == "COMPOSITOR" and m.node_group and m.node_group.name.startswith(name)
        for m in getattr(strip, "modifiers", ())
    )


def has_recap(strip) -> bool:
    return has_group(strip, RECAP_GROUP)


class BAC_OT_vse_add_recap(Operator):
    """Frame the previous episode as a recap"""

    bl_description = (
        "Put the selected strips (the previous episode's video, and its sound if selected) into a meta strip "
        "with the BAC Recap frame: a window with the intro's aperture frame and signal breakup, and a label. "
        "Its settings are in the meta strip's Modifiers panel"
    )
    bl_idname = "sequencer.bac_add_recap"
    bl_label = "Add Recap"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        if not recap_supported():
            cls.poll_message_set("The recap needs Blender 5.2 or newer (Compositor strip modifier, String to Image)")
            return False
        return _common.has_sequencer(context)

    def execute(self, context):
        seqed = _common.edit_scene(context).sequence_editor
        chosen = [x for x in _common.strips(seqed) if x.select]
        if not any(x.type not in SOUND_TYPES for x in chosen):
            self.report({"WARNING"}, "Select the previous episode's strip (and its sound, if it should play)")
            return {"CANCELLED"}
        group = recap_group(context)
        if group is None:
            self.report({"ERROR"}, f"No {RECAP_GROUP} in the asset library ({library_folder(context)}/recap/)")
            return {"CANCELLED"}
        if len(chosen) == 1 and chosen[0].type == "META":
            meta = chosen[0]  # a meta made earlier: the recap goes on it
            if has_recap(meta):
                self.report({"INFO"}, "This meta strip already has the recap")
                return {"CANCELLED"}
        else:
            channel, start, end = logic.span((x.channel, x.frame_final_start, x.frame_final_end) for x in chosen)
            above = logic.free_channel(occupied(seqed), start, end, lowest=max(x.channel for x in chosen) + 1)
            meta = _common.strips(seqed).new_meta("BAC Recap", above, start)
            for strip in chosen:
                strip.move_to_meta(meta)
            meta.frame_final_start, meta.frame_final_end = start, end
            meta.channel = channel
        modifier = meta.modifiers.new(RECAP_GROUP, "COMPOSITOR")
        modifier.node_group = group
        meta.blend_type = "ALPHA_OVER"
        for x in _common.strips(seqed):
            x.select = x == meta
        seqed.active_strip = meta
        self.report({"INFO"}, f"Recap on '{meta.name}' – Eyebrow, Title and the window in its Modifiers panel")
        return {"FINISHED"}


def group_input_ids(group) -> dict:
    """Input names of a node group and their identifiers."""
    return {i.name: i.identifier for i in group.interface.items_tree if getattr(i, "in_out", None) == "INPUT"}


def thumbnail_strip(context):
    """The thumbnail strip meant: the active one, else the one under the playhead, else the first."""
    seqed = _common.edit_scene(context).sequence_editor
    found = [x for x in _common.strips(seqed) if has_group(x, THUMBNAIL_GROUP)]
    if seqed.active_strip in found:
        return seqed.active_strip
    frame = _common.edit_scene(context).frame_current
    here = [x for x in found if x.frame_final_start <= frame < x.frame_final_end]
    return (here or sorted(found, key=lambda x: x.frame_final_start) or [None])[0]


class BAC_OT_vse_add_thumbnail(Operator):
    """Make the video's thumbnail from the frame under the playhead"""

    bl_description = (
        "Add an adjustment strip with the BAC Thumbnail look above the frame under the playhead: the frame, "
        "graded, on the left two thirds and a panel with eyebrow, title and text on the right third. "
        "Its settings are in the strip's Modifiers panel; Export Thumbnail writes the picture"
    )
    bl_idname = "sequencer.bac_add_thumbnail"
    bl_label = "Add Thumbnail"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        if not recap_supported():
            cls.poll_message_set(
                "The thumbnail needs Blender 5.2 or newer (Compositor strip modifier, String to Image)"
            )
            return False
        return _common.has_sequencer(context)

    def execute(self, context):
        scene = _common.edit_scene(context)
        seqed = scene.sequence_editor
        group = library_group(context, THUMBNAIL_GROUP, "bac-thumbnail")
        if group is None:
            self.report({"ERROR"}, f"No {THUMBNAIL_GROUP} in the asset library ({library_folder(context)}/thumbnail/)")
            return {"CANCELLED"}
        start = scene.frame_current
        end = start + THUMBNAIL_FRAMES
        top = max((c for c, s, e in occupied(seqed) if s < end and start < e), default=0)
        channel = logic.free_channel(occupied(seqed), start, end, lowest=top + 1)  # above all that is there
        names = {x.name for x in _common.strips(seqed)}
        name = next(n for n in [THUMBNAIL_GROUP, *(f"{THUMBNAIL_GROUP} {c}" for c in "BCDEFGH")] if n not in names)
        strip = _common.strips(seqed).new_effect(
            name=name, type="ADJUSTMENT", channel=channel, frame_start=start, length=THUMBNAIL_FRAMES
        )
        modifier = strip.modifiers.new(THUMBNAIL_GROUP, "COMPOSITOR")
        modifier.node_group = group
        episode = logic.episode_id(bpy.data.filepath)
        if episode:
            set_input(modifier, group_input_ids(group)["Eyebrow"], f"DEVLOG · {episode}")
        for x in _common.strips(seqed):
            x.select = x == strip
        seqed.active_strip = strip
        self.report({"INFO"}, f"'{name}' added – title, text and look in its Modifiers panel, then Export Thumbnail")
        return {"FINISHED"}


class BAC_OT_vse_export_thumbnail(Operator):
    """Write the thumbnail as PNG, JPG and WebP, and a JPG under 2 MB"""

    bl_description = (
        "Render the frame under the thumbnail strip at full size into thumbnail/ next to the edit: PNG, JPG "
        "and WebP, and a JPG under 2 MB for YouTube. The strip is muted afterwards, so it stays out of the video"
    )
    bl_idname = "sequencer.bac_export_thumbnail"
    bl_label = "Export Thumbnail"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        if not bpy.data.filepath:
            cls.poll_message_set("Save the edit first: the pictures go next to it")
            return False
        return _common.has_sequencer(context)

    def execute(self, context):
        scene = _common.edit_scene(context)
        strip = thumbnail_strip(context)
        if strip is None:
            self.report({"WARNING"}, "No thumbnail strip in this edit – Add Thumbnail makes one")
            return {"CANCELLED"}
        folder = Path(bpy.path.abspath("//thumbnail"))
        folder.mkdir(parents=True, exist_ok=True)
        stem = logic.thumbnail_stem(logic.episode_id(bpy.data.filepath), strip.name, THUMBNAIL_GROUP)
        png = folder / f"{stem}.png"
        render, settings = scene.render, scene.render.image_settings
        keep = {
            "frame": scene.frame_current,
            "mute": strip.mute,
            "percentage": render.resolution_percentage,
            "filepath": render.filepath,
            "use_file_extension": render.use_file_extension,
            **{
                k: getattr(settings, k)
                for k in ("media_type", "file_format", "color_mode", "color_depth", "compression")
                if hasattr(settings, k)
            },
        }
        try:
            strip.mute = False
            scene.frame_set(strip.frame_final_start)
            render.resolution_percentage = 100
            render.use_file_extension = False
            if hasattr(settings, "media_type"):
                settings.media_type = "IMAGE"
            settings.file_format, settings.color_mode, settings.color_depth, settings.compression = (
                "PNG",
                "RGB",
                "8",
                60,
            )
            render.filepath = str(png)
            bpy.ops.render.render(write_still=True, scene=scene.name)
        finally:
            for key in ("media_type", "file_format", "color_mode", "color_depth", "compression"):
                if key in keep:
                    try:
                        setattr(settings, key, keep[key])
                    except TypeError:  # a depth or mode the restored format does not have
                        pass
            render.resolution_percentage, render.filepath = keep["percentage"], keep["filepath"]
            render.use_file_extension = keep["use_file_extension"]
            scene.frame_set(keep["frame"])
        strip.mute = True
        if not png.is_file():
            self.report({"ERROR"}, f"The render did not write {png.name}")
            return {"CANCELLED"}
        small = self.convert(png, folder, stem)
        note = f", {small.name} ({small.stat().st_size / 1e6:.1f} MB)" if small else "; no JPG got under 2 MB"
        self.report({"INFO"}, f"Thumbnail in {folder}: {stem}.png, .jpg, .webp{note}. The strip is muted now (H)")
        return {"FINISHED"}

    @staticmethod
    def convert(png: Path, folder: Path, stem: str) -> Path | None:
        """JPG and WebP of the PNG, and the first JPG of ``export_attempts`` under the limit."""
        image = bpy.data.images.load(str(png), check_existing=False)
        small = None
        try:
            width = image.size[0]
            for file_format, suffix, quality in (("JPEG", ".jpg", 95), ("WEBP", ".webp", 92)):
                image.file_format = file_format
                image.save(filepath=str(folder / f"{stem}{suffix}"), quality=quality)
            target = folder / f"{stem} 2mb.jpg"
            image.file_format = "JPEG"
            for w, quality in logic.export_attempts(width):
                if w != image.size[0]:
                    image.scale(w, round(image.size[1] * w / image.size[0]))
                image.save(filepath=str(target), quality=quality)
                if target.stat().st_size <= THUMBNAIL_LIMIT:
                    small = target
                    break
            else:
                target.unlink(missing_ok=True)
        finally:
            bpy.data.images.remove(image)
        return small


def stinger_strips(scene) -> list:
    seqed = scene.sequence_editor
    return [x for x in _common.strips(seqed) if x.get(STINGER_KEY) in STINGER_NAMES] if seqed else []


def stinger_sound(path: Path):
    """The sound data-block of a file, loaded once; relative to the edit when it is saved."""
    for sound in bpy.data.sounds:
        if Path(bpy.path.abspath(sound.filepath)).resolve() == path.resolve():
            return sound
    sound = bpy.data.sounds.load(str(path), check_existing=True)
    if bpy.data.filepath:
        try:
            sound.filepath = bpy.path.relpath(str(path))
        except ValueError:  # another drive
            pass
    return sound


def apply_stinger(context, scene) -> list[str]:
    """Give every stinger strip of the edit the chosen track and levels. Returns the missing files."""
    s = getattr(scene, "bac_vse_tools", None)
    if s is None:
        return []
    audio = library_folder(context) / "intro" / "audio"
    missing = []
    for strip in stinger_strips(scene):
        part = strip[STINGER_KEY]
        music, transition = logic.stinger_files(
            audio, int(strip.get("bac_stinger_frames", 100)), s.stinger_track, s.stinger_clean
        )
        path = music if part == "music" else transition
        if path.is_file():
            if Path(bpy.path.abspath(strip.sound.filepath)).resolve() != path.resolve():
                strip.sound = stinger_sound(path)
        else:
            missing.append(str(path))
        strip.volume = logic.db_to_gain(s.stinger_music_db if part == "music" else s.stinger_transition_db)
    return missing


def intro_strip(context):
    """The intro the stinger goes under: the active strip, else a selected one, else the one under the
    playhead – a strip whose name starts with BAC Intro (the scene strip or its rendered frames)."""
    seqed = _common.edit_scene(context).sequence_editor
    if seqed is None:
        return None
    found = [x for x in _common.strips(seqed) if x.name.lower().startswith("bac intro") and x.type not in SOUND_TYPES]
    if seqed.active_strip in found:
        return seqed.active_strip
    frame = _common.edit_scene(context).frame_current
    selected = [x for x in found if x.select]
    here = [x for x in found if x.frame_final_start <= frame < x.frame_final_end]
    return (selected or here or [None])[0]


class BAC_OT_vse_add_stinger(Operator):
    """Lay the intro's stinger under the intro, as its two stems"""

    bl_description = (
        "Add the intro's stinger as two sound strips, Music and Transition, at the start of the BAC Intro "
        "strip (selected or under the playhead; else at the playhead, in the version set below). Track, "
        "Clean Music and the two levels below change them at any time"
    )
    bl_idname = "sequencer.bac_add_stinger"
    bl_label = "Add Intro Stinger"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _common.edit_scene(context) is not None

    def execute(self, context):
        scene = _common.edit_scene(context)
        s = settings_of(context)
        seqed = _common.ensure_sequence_editor(scene)
        intro = intro_strip(context)
        if intro is not None:
            start, frames = intro.frame_final_start, logic.stinger_frames(intro.frame_final_duration)
        else:
            start, frames = scene.frame_current, int(s.stinger_length)
        audio = library_folder(context) / "intro" / "audio"
        paths = logic.stinger_files(audio, frames, s.stinger_track, s.stinger_clean)
        lost = [str(p) for p in paths if not p.is_file()]
        if lost:
            self.report({"ERROR"}, f"Stinger not found: {lost[0]} – unpack it into {audio}")
            return {"CANCELLED"}
        for old in stinger_strips(scene):  # one stinger per intro: replace one that starts here
            if old.frame_final_start == start:
                _common.remove_strip(seqed, old)
        channel = logic.free_channel(occupied(seqed), start, start + frames, lowest=1, span=2)
        for offset, (part, path) in enumerate(zip(("music", "transition"), paths, strict=True)):
            strip = _common.strips(seqed).new_sound(STINGER_NAMES[part], str(path), channel + offset, start)
            strip.sound = stinger_sound(path)
            strip[STINGER_KEY] = part
            strip["bac_stinger_frames"] = frames
        apply_stinger(context, scene)
        version = "sponsored" if frames == 165 else "regular"
        where = f"under {intro.name}" if intro else "at the playhead"
        self.report(
            {"INFO"},
            f"Stinger Track {s.stinger_track} ({version}, {frames} frames) {where}, channels {channel}–{channel + 1}",
        )
        return {"FINISHED"}


# -- panel -----------------------------------------------------------------------------------


class BAC_PT_vse_assets(Panel):
    bl_label = "BAC Assets"
    bl_space_type = "SEQUENCE_EDITOR"
    bl_region_type = "UI"
    bl_category = _common.CATEGORY
    bl_order = 3

    def draw(self, context):
        s = settings_of(context)
        col = self.layout.column(align=True)
        col.label(text="Graphics from the BAC asset library")
        col.operator(BAC_OT_vse_add_asset.bl_idname, icon="ADD")
        col.operator(BAC_OT_vse_update_qr.bl_idname, icon="FILE_REFRESH")
        col.operator(BAC_OT_vse_pointer_to_cursor.bl_idname, icon="PIVOT_CURSOR")
        col.operator(BAC_OT_vse_bake_strip.bl_idname, icon="RENDER_ANIMATION")
        col.operator(BAC_OT_vse_add_recap.bl_idname, icon="IMAGE_REFERENCE")
        row = col.row(align=True)
        row.operator(BAC_OT_vse_add_thumbnail.bl_idname, icon="IMAGE_DATA")
        row.operator(BAC_OT_vse_export_thumbnail.bl_idname, icon="EXPORT", text="Export")
        box = self.layout.box()
        box.label(text="Intro Stinger")
        box.operator(BAC_OT_vse_add_stinger.bl_idname, icon="SOUND")
        col = box.column()
        col.use_property_split = True
        col.prop(s, "stinger_track")
        col.prop(s, "stinger_clean")
        col.prop(s, "stinger_music_db")
        col.prop(s, "stinger_transition_db")
        col.prop(s, "stinger_length")
        box = self.layout.box()
        box.label(text="Markdown Cards")
        box.operator(BAC_OT_vse_add_markdown.bl_idname, icon="TEXT")
        box.operator(BAC_OT_vse_fit_to_window.bl_idname, icon="FULLSCREEN_ENTER")
        col = box.column()
        col.use_property_split = True
        for prop in ("md_file", "md_layout", "md_theme"):
            col.prop(s, prop)
        if s.md_layout == "credits":
            col.prop(s, "page_seconds", text="Hold (s)")
        else:
            col.prop(s, "page_seconds")
        if s.md_layout.startswith("credits"):
            for prop in ("credits_fade", "rise", "scroll_speed"):
                col.prop(s, prop)
        else:
            col.prop(s, "fade_frames")


CLASSES = (
    BacVseToolsPreferences,
    BAC_OT_vse_add_asset,
    BAC_OT_vse_update_qr,
    BAC_OT_vse_pointer_to_cursor,
    BAC_OT_vse_bake_strip,
    BAC_OT_vse_add_markdown,
    BAC_OT_vse_fit_to_window,
    BAC_OT_vse_add_recap,
    BAC_OT_vse_add_thumbnail,
    BAC_OT_vse_export_thumbnail,
    BAC_OT_vse_add_stinger,
    BAC_PT_vse_assets,
)

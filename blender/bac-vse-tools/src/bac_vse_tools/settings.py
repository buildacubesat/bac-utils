# SPDX-License-Identifier: MIT
"""The extension's settings: one property group on the scene, so they are saved with the file.

The three tools read their options from here; the panels draw them below
the operator buttons, as the Project & Tooling Guide §5.2 asks.
"""

from __future__ import annotations

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import PropertyGroup

from ._common import edit_scene

__all__ = ["BacVseToolsSettings", "SETTINGS_ATTR", "settings_of", "register", "unregister"]

SETTINGS_ATTR = "bac_vse_tools"

PROXY_SCOPES = (
    ("CURRENT", "From Current Frame", "Movie strips that start at or after the current frame"),
    ("SELECTED", "Selected", "The selected movie strips"),
    ("ALL", "All", "Every movie strip in the sequencer"),
)


def _relative_paths() -> dict:
    """Newer Blender versions ask for this option before a path may start with // (relative to the file)."""
    try:
        StringProperty(subtype="FILE_PATH", options={"PATH_SUPPORTS_BLEND_RELATIVE"})
    except TypeError:
        return {}
    return {"options": {"PATH_SUPPORTS_BLEND_RELATIVE"}}


_RELATIVE_PATHS = _relative_paths()
MD_LAYOUTS = (
    ("full", "Full Screen", "The card fills the screen"),
    ("left", "Left of a Window", "The card on the left, a window for video or stills on the right"),
    ("right", "Right of a Window", "A window for video or stills on the left, the card on the right"),
    ("credits", "Credits", "A centered column: rises in, scrolls when it is taller than the frame"),
    ("credits-left", "Credits, Left Half", "A card on the left half, the right half free; more names, more pages"),
    ("credits-right", "Credits, Right Half", "A card on the right half, the left half free; more names, more pages"),
)
PROXY_SIZES = (
    ("25", "25 %", "Quarter resolution"),
    ("50", "50 %", "Half resolution"),
    ("75", "75 %", "Three quarters"),
    ("100", "100 %", "Full resolution"),
)


def _stinger_changed(self, context) -> None:
    from . import bac_assets  # the stinger strips follow the settings at once

    bac_assets.apply_stinger(context, edit_scene(context))


class BacVseToolsSettings(PropertyGroup):
    # Bulk Import
    import_dir: StringProperty(
        name="Folder",
        description="Folder whose video and audio files are imported one after the other, in name order",
        subtype="DIR_PATH",
    )
    pause_seconds: FloatProperty(
        name="Pause (s)",
        description="Wait between two imports so the interface stays responsive",
        default=0.1,
        min=0.01,
        soft_max=1.0,
    )
    retries_per_file: IntProperty(
        name="Retries per File",
        description="How often a file that fails to import is tried again before it is skipped",
        default=2,
        min=0,
        soft_max=5,
    )
    min_length: FloatProperty(
        name="Minimum Length (s)",
        description="Clips shorter than this are left out; 0 keeps every clip",
        default=5.0,
        min=0.0,
        soft_max=30.0,
    )
    match_fps: BoolProperty(
        name="Match Scene FPS",
        description="Set the scene frame rate from the first clip when the sequencer is still empty",
        default=True,
    )
    autosave: BoolProperty(
        name="Autosave Copies",
        description="Write a copy of the file into the autosave folder after every clip; the open file is never saved",
        default=False,
    )
    autosave_dir: StringProperty(
        name="Autosave Folder",
        description="Where the copies go; required when autosave is on",
        subtype="DIR_PATH",
    )

    # Sequential Proxies
    proxy_scope: EnumProperty(
        name="Strips",
        description="Which movie strips get a proxy",
        items=PROXY_SCOPES,
        default="CURRENT",
    )
    proxy_size: EnumProperty(
        name="Proxy Size",
        description="Resolution of the proxies as a share of the original",
        items=PROXY_SIZES,
        default="25",
    )
    skip_existing: BoolProperty(
        name="Skip Existing",
        description="Leave a strip alone when its proxy file already exists instead of building it again",
        default=True,
    )
    stable_time: FloatProperty(
        name="Stable Time (s)",
        description="Seconds the proxy file must stay unchanged before the next strip starts",
        default=2.0,
        min=0.5,
        max=10.0,
    )
    check_interval: FloatProperty(
        name="Check Interval (s)",
        description="Seconds between two looks at the proxy file",
        default=0.5,
        min=0.1,
        max=5.0,
    )
    timeout_seconds: IntProperty(
        name="Timeout (s)",
        description="Seconds to wait for one proxy before the strip is skipped",
        default=180,
        min=10,
        soft_max=1800,
    )
    # BAC Assets: Markdown cards
    md_file: StringProperty(
        name="Markdown File",
        description="The Markdown file to add as cards; bac-md-card renders it beside the file",
        subtype="FILE_PATH",
        **_RELATIVE_PATHS,
    )
    md_layout: EnumProperty(
        name="Layout",
        description="How the Markdown sits on the screen",
        items=MD_LAYOUTS,
        default="full",
    )
    md_theme: EnumProperty(
        name="Look",
        description="Dark (Graphite Well) or light (paper), as the lower thirds",
        items=(("dark", "Dark", "Graphite Well"), ("light", "Light", "Paper")),
        default="dark",
    )
    page_seconds: FloatProperty(
        name="Page Length (s)",
        description="How long each page of a card stays",
        default=5.0,
        min=0.2,
        soft_max=30.0,
    )
    fade_frames: IntProperty(
        name="Fade (frames)",
        description="Fade in at the first page and out at the last; 0 cuts",
        default=6,
        min=0,
        soft_max=25,
    )
    scroll_speed: FloatProperty(
        name="Speed (px/s)",
        description="How fast the credits rise in and scroll, in pixels of a 3840 × 2160 frame per second",
        default=150.0,
        min=10.0,
        soft_max=600.0,
    )
    rise: FloatProperty(
        name="Rise (px)",
        description="How far below their place the credits come in, in pixels of a 3840 × 2160 frame; 0: fade only",
        default=120.0,
        min=0.0,
        soft_max=600.0,
    )
    credits_fade: IntProperty(
        name="Fade (frames)",
        description="The credits' fade in and out, and the cross-fade between pages of the half-frame credits",
        default=20,
        min=0,
        soft_max=50,
    )

    # BAC Assets: intro stinger
    stinger_track: EnumProperty(
        name="Track",
        description="Which stinger plays under the intro",
        items=(
            ("5", "Track 5", "The short edit: the downbeat lands at 2.12 s, as the tagline completes"),
            ("8", "Track 8", "The original tempo, 20 pulses skipped between the attacks"),
        ),
        default="5",
        update=_stinger_changed,
    )
    stinger_clean: BoolProperty(
        name="Clean Music",
        description="The same music without the channel dropouts and bleed (Alternate/Clean-Music)",
        default=False,
        update=_stinger_changed,
    )
    stinger_music_db: FloatProperty(
        name="Music (dB)",
        description="Level of the Music stem; 0 dB with Transition at 0 dB is the approved mix",
        default=0.0,
        min=-60.0,
        soft_min=-24.0,
        max=12.0,
        step=50,
        precision=1,
        update=_stinger_changed,
    )
    stinger_transition_db: FloatProperty(
        name="Transition (dB)",
        description="Level of the Transition stem (crackle and contact sounds), set apart from the music",
        default=0.0,
        min=-60.0,
        soft_min=-24.0,
        max=12.0,
        step=50,
        precision=1,
        update=_stinger_changed,
    )
    stinger_length: EnumProperty(
        name="Version",
        description="Used when Add Intro Stinger finds no intro strip under the playhead or selected",
        items=(("100", "Regular", "100 frames, 4.0 s"), ("165", "Sponsored", "165 frames, 6.6 s")),
        default="100",
    )


def settings_of(context) -> BacVseToolsSettings:
    return getattr(edit_scene(context), SETTINGS_ATTR)


def register() -> None:
    bpy.utils.register_class(BacVseToolsSettings)
    setattr(bpy.types.Scene, SETTINGS_ATTR, PointerProperty(type=BacVseToolsSettings))


def unregister() -> None:
    if hasattr(bpy.types.Scene, SETTINGS_ATTR):
        delattr(bpy.types.Scene, SETTINGS_ATTR)
    bpy.utils.unregister_class(BacVseToolsSettings)

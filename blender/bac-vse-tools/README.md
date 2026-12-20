# bac-vse-tools v1.3.0

Build a CubeSat – one Blender extension for the Video Sequencer with the helpers the BAC video work keeps needing: a bulk importer that lays a folder of clips end to end, a proxy builder that takes one strip at a time, a meta separator that keeps the trim, and the BAC Assets tools that bring the devlog's graphics into the edit – lower thirds and callouts from the asset library, their QR codes, Markdown cards, the credits and the recap frame. They appear as four panels in the VSE sidebar's VSE Tools tab (press N in the sequencer), and the meta separator also in the Strip menu.

The extension replaces the three 1.x add-ons `vse_bulk_import_addon.py`, `vse_build_proxies_addon.py` and `unmeta_trim_addon.py`; §6 lists what changed.

## 1. Install

Blender 4.2 LTS or newer. Build the zip from `src/bac_vse_tools/` (the manifest sits at its root, so a plain archive of that folder is what Blender expects):

```sh
cd blender/bac-vse-tools/src/bac_vse_tools
zip -r ../../bac_vse_tools-1.3.0.zip . -x '__pycache__/*'
# or, with Blender on the PATH, the validating way:
blender --command extension build --source-dir . --output-dir ../..
```

Then in Blender: Edit → Preferences → Get Extensions → the drop-down at the top right → Install from Disk, and choose the zip (dropping the zip into the Blender window works too). The tab appears in the sequencer's sidebar once a Video Sequencer editor is open. Updating is the same with a newer zip; Blender keeps the settings, which live in the `.blend` file (§4).

## 2. Bulk Import

Imports every video and audio file of a folder, in natural name order (`clip2` before `clip10`), one file per timer tick, each at the end of what is already on the timeline. Videos go through Blender's own Add Movie, so the layout is Blender's – the sound strip on channel 1 and the movie above it on channel 2 – and so is the sync: a clip whose frame rate differs from the scene's is retimed rather than stretched, and the audio keeps its stream offset. Audio-only files land on channel 1. Clips shorter than Minimum Length are left out, a file Blender cannot decode is retried and then skipped, and a clip without an audio track gets no sound strip. With Match Scene FPS on, the first readable video imported into an empty sequencer sets the scene's frame rate (29.97 becomes 30 over 1.001, as Blender stores it) and is added again at that rate; the summary names the change. Esc cancels, and the editor stays usable while the run goes on; the status box and Blender's status bar show the progress, and the result (imported, too short, failed) stays in the status box afterwards.

Autosave Copies is off by default. On, it writes a copy of the file into the Autosave Folder after every clip (`<file>_import_0007_of_0120.blend`) and asks for confirmation before the run starts. The open file itself is never saved by this tool – the 1.x add-on saved it after every clip, which made undo meaningless, and wrote the copies into the media folder.

Settings: Folder, Pause (s), Retries per File, Minimum Length (s), Match Scene FPS, Autosave Copies, Autosave Folder.

## 3. Sequential Proxies

Builds the proxies of the movie strips one after the other: select one, start Blender's build as a background job, watch the proxy file until it exists, has changed since the build was triggered and has stayed unchanged for Stable Time (s), then the next. Blender's own Rebuild Proxy queues every selected strip into one job with no per-strip progress and no way to stop between strips; this one shows which strip is building, reports each result, and stops on Esc. Blender exposes no status for the proxy job to Python, so the proxy file is the signal; Blender writes it under a temporary name and renames it when complete, so Stable Time is a margin, not a measurement. Timeout (s) bounds the wait for one strip whether the file has appeared or not; a timed-out strip is reported and the run moves on. With Skip Existing on (the default), a strip whose proxy file is already there is left alone – a second run over the same timeline builds only what is missing; off, every candidate is rebuilt. A strip that uses a custom proxy file is skipped (Blender builds nothing for it), two strips on the same file share one proxy and are built once, and movie strips inside meta strips are left out and counted, because Blender's build only reaches the open level of the timeline. The selection is put back when the run ends. The proxy file is looked for where Blender writes it – `BL_proxy/<file name>/proxy_25.avi` beside the source, the strip's own proxy directory, or the sequencer's project proxy directory (`//BL_proxy` beside the `.blend` when that setting is empty; for a file that was never saved that is a `BL_proxy` folder in Blender's working directory), whichever applies.

Settings: Strips (From Current Frame, Selected, All), Proxy Size (25 %, 50 %, 75 %, 100 %), Skip Existing, Stable Time (s), Check Interval (s), Timeout (s).

## 4. Strip Utilities

Separate Meta (Preserve Trim) ungroups the selected meta strips and clips their former children to the metas' in and out points. A child that lies entirely outside the meta's range would be removed; the operator says how many and asks first. The button is in the Strip Utilities panel and in the sequencer's Strip menu.

The settings of all three tools are one property group on the scene (`scene.bac_vse_tools`), saved with the `.blend` file. Labels are title case and carry units in parentheses, every property has a description for the tooltip, and each panel is laid out label → button → properties, as the BAC Project & Tooling Guide §5 asks (the guide calls them sub-panels; in Blender's terms they are the three panels of the VSE Tools category).

## 5. BAC Assets

The devlog's graphics live in their own repository (bac-ops, `video/`): one generated `.blend` per kind of asset, each scene a ready graphic at 3840 × 2160. This panel brings them into the edit and does the parts that need Python while editing. It holds no assets itself.

| Button | What it does |
| :-- | :-- |
| Add BAC Asset | Lists the scenes of the newest revision of every `.blend` in the asset library and its subfolders (`name-v0r6.blend` over `name-v0r5.blend`; previews and the intro's Earth and sky scenes left out), appends the chosen one and adds it as a scene strip at the current frame, on the lowest free channel, blending Alpha Over. |
| Update QR Codes | For every lower third in the file whose QR URL changed: encodes the URL (error correction M) as a small image, one pixel per module, packs it into the file and hands it to the lower third, which draws the modules as geometry. Until then the lower third shows warning stripes instead of a code. |
| Pointer to Cursor | Click into the preview where the callout should point (that sets the 2D cursor), select the callout's strip, press the button: Pointer Position is set and the pointer switched on. Works at any edit resolution. |
| Add Recap | Puts the selected strips – the previous episode's video, and its sound if selected – into a meta strip and adds a Compositor modifier with the `BAC Recap` node group, appended from the newest `bac-recap-v*.blend` in the asset library. The meta renders at the edit's resolution, so the recap's label and frame stay sharp whatever the clip's resolution. Eyebrow, Title, the window's Size and Center, Dim and the look are inputs in the meta's Modifiers panel; the transitions follow the meta's start and end. On a meta selected alone it adds the modifier to that meta. Needs Blender 5.2 or newer (String to Image and Strip Info in the compositor); grayed out before. |
| Add Thumbnail | Adds a one-second adjustment strip above everything under the playhead, with a Compositor modifier and the `BAC Thumbnail` node group, appended from the newest `bac-thumbnail-v*.blend` in the asset library. The frame below, graded (Exposure, Contrast, Saturation) and moved (Shift, Zoom), fills the left two thirds; on the right third sits a card (or, with Card off, a flat panel) with kicker and eyebrow, Title, optional Text and the BAC logo, in the Graphite, Paper or Hero Blue look. A Callout – a pill with a line and a ring, in any color – points at something in the frame. The Eyebrow gets the episode from the edit's path (`s03e11` gives `DEVLOG · S03E11`). A second strip is named `BAC Thumbnail B`, for A/B variants. Needs Blender 5.2 or newer. |
| Export Thumbnail | Renders the frame under the thumbnail strip (the active one, else the one under the playhead) at full size, whatever the preview percentage, into `thumbnail/` next to the edit: `s03e11 thumb.png`, `.jpg`, `.webp`, and `s03e11 thumb 2mb.jpg`, a JPG under 2 MB for YouTube – quality falls first, then the size, never below 1280 px wide. A variant strip adds its letter (`s03e11 thumb B.png`). The strip is muted afterwards, so it stays out of the video; H shows it again. |
| Add Intro Stinger | Lays the intro's stinger under the intro as its two stems, `BAC Stinger Music` and `BAC Stinger Transition`, on two free channels from channel 1 up. It starts with the `BAC Intro` strip that is active, selected or under the playhead and takes the stinger of its length (100 frames regular, 165 sponsored); without one, at the playhead in the Version set below. The files come from `intro/audio/` in the asset library, laid out as delivered (`100f-Unsponsored/Track-5/Stems/…`). Below the button: Track (5 or 8), Clean Music (the Music stem without dropouts), Music (dB) and Transition (dB) – they change every stinger in the edit at once; 0 dB on both is the approved mix, sample for sample. Adding again at the same intro replaces the stinger. |
| Bake to Image Strip | Renders the selected scene strips once into PNG sequences in `bac-baked/` beside the file and adds them as image strips over the scene strips, which are muted. A finished lower third then costs nothing on export. Blender is busy while it renders. |
| Add Markdown | Runs `bac-md-card` (bac-utils `tools/`) on the Markdown File with the chosen Layout and Look, then adds the pages at the current frame: one image strip per page, Page Length (s) each, with a Fade (frames) at the start and end. The credits come in Rise (px) below their place, moving up at Speed (px/s) while they fade in over their own Fade (frames), and ease to a stop: the column (Credits) scrolls on first while it is taller than the frame, then holds for Hold (s) and fades out; the half-frame card (Credits, Left Half or Right Half) turns its pages after Page Length (s) each: the text fades out to the empty card and the next page fades in. Without `bac-md-card` it adds the pages rendered earlier, or names the command to run in a terminal. |
| Fit to Window | With a left or right Markdown card as the active strip, fits the other selected movie, image or scene strips into the card's window: scaled to fill it and cropped to it. Put the video below the card; the card's bezel covers its edge. |

Settings in the extension's preferences: Asset Library (default `~/bac/bac-ops/video`, or `BAC_ASSET_LIBRARY` from the environment) and bac-md-card Command. In the Flatpak build of Blender, Add Markdown starts `bac-md-card` on the host through `flatpak-spawn --host`. QR codes are encoded by segno (BSD-3-Clause), bundled as a wheel.

## 6. What Changed Against the 1.x Add-ons

Must-fix items from the batch review: Bulk Import no longer saves the open file after every clip and no longer writes copies into the media folder (autosave is opt-in, into a folder of your choice, confirmed before the run); the proxy timeout now covers the whole wait and a proxy left over from an earlier build no longer counts as done; Separate Meta asks before it removes strips. Found while porting: the 1.x proxy builder called the synchronous path of Rebuild Proxy, so each encode blocked the interface and the file-watching that followed waited on a file that was already complete – the build is now a background job and the wait clock starts after it is triggered; its proxy path used the strip's name where Blender uses the file's, so a renamed strip's proxy was never found, and the project proxy directory was not resolved at all; its modal swallowed every click and key for the whole run. Also: settings in a property group instead of operator properties the panel reset on every redraw (the 1.x Bulk Import rows did nothing), the folder is a setting instead of a file browser, the Add Movie operator is called with explicit arguments and `set_view_transform` off (it otherwise switches the scene's color management on the first import), the scene frame rate is written in the `fps / fps_base` form (Blender's `use_framerate` writes `3 / 0.1` for 30 fps), unreadable files are retried and then reported, the orphan sound datablocks of removed strips are cleaned up, Skip Existing and the custom and project proxy directories, movie strips inside metas and duplicate files handled, proxy size and scope as settings, the strips' selection restored after a proxy run, natural file order, the `strips` API with a fallback to `sequences` for 4.2 and 4.3, `cancel()` on both modal operators so a file load mid-run releases the timer, one extension with a manifest instead of three `bl_info` add-ons, MIT.

## 7. Tests

`tests/test_logic.py` covers the parts that need no Blender (file listing, frame maths, the proxy wait, the trim plan) on any Python; `tests/test_blender.py` runs inside Blender's Python when the `bpy` module is importable (`uv pip install bpy` in a Python 3.11 environment gives a headless Blender 4.5) and skips otherwise: registration, the 4.2 API fallback, the three tools' work on a sequencer made from ffmpeg-generated clips at 25 and 30 fps (the add operators run under a context override with a Video Sequencer area), proxies built as jobs into the three storage locations, the BAC Assets tools on a small asset library written by the test (revisions, QR image against segno's matrix, the pointer from a preview cursor, Markdown pages, the credits' motion and the window fit, the recap's meta strip, the thumbnail and its export, the stinger, a bake), and the zip installed and enabled by a second headless Blender, the bundled segno included. The Blender tests need `segno` in that environment too (`uv pip install segno`). Under Blender 5.3's `bpy`, the bulk import, proxy and meta tests fail at the poll of Blender's own add and meta operators, which want a sequencer scene in the context there; the CI's 4.5 runs all of them. The modal timers, the confirm dialogs and the panels themselves need a window and are checked by hand in Blender.

```sh
uv run pytest blender                    # the logic tests; the Blender ones skip
.venv-bpy/bin/python -m pytest blender   # with bpy and ffmpeg: all of them
```

The repository's CI runs the Blender tests in a job of their own (`.github/workflows/blender.yml`: Python 3.11, the `bpy` wheel, ffmpeg) when something under `blender/` changes, and on request.

## 8. Version History

| Version | Date | Change |
| :-- | :-- | :-- |
| 1.1.0 | 2026-12-02 | BAC Assets, a fourth panel: Add BAC Asset, Update QR Codes, Pointer to Cursor, Bake to Image Strip, Add Markdown (credits that rise in, as a column or on half the frame), Fit to Window and Add Recap (§5); segno bundled as a wheel; preferences for the asset library and the bac-md-card command. 17 new tests, 6 of them inside Blender. |
| 1.2.0 | 2026-12-16 | Add Thumbnail and Export Thumbnail: the video's thumbnail from a frame of the edit, with the `BAC Thumbnail` node group of the asset library, exported as PNG, JPG, WebP and a JPG under 2 MB. 3 new tests, 1 of them inside Blender. |
| 1.3.0 | 2026-12-20 | Add Intro Stinger: the intro's stinger as Music and Transition stems, with Track, Clean Music and a level for each stem in the BAC Assets panel. 2 new tests, 1 of them inside Blender. |
| 1.0.1 | 2026-11-28 | American spelling: the summary of a stopped run reads "Canceled". Blender's own `CANCELLED` result is unchanged. |
| 1.0.0 | 2026-10-07 | The three 1.x add-ons (`vse_bulk_import_addon.py` 1.3.0, `vse_build_proxies_addon.py` 1.2.0, `unmeta_trim_addon.py` 1.0.0) as one Blender extension with a manifest, three panels under VSE Tools, settings in a property group on the scene, and the changes in §6. 34 tests, 26 of them inside a headless Blender 4.5. |

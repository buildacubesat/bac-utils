# bac-imu-view v0.2.0

Build a CubeSat – a live 3D view of the CM5 carrier's orientation in the browser. It reads the BNO086 rotation vector that `HkCollector` sends as `imuQuatW/X/Y/Z` from the F Prime GDS and turns a 3D model of the board with it. Built for the CM5 carrier video; `TODO.md` has the plan to make it general-purpose.

## 1. Install

From the bac-utils checkout:

```bash
uv tool install ./tools/bac-imu-view
```

The board model (23 MB) is not in the repository. The first run downloads it from the CM5 carrier's v2r2 release into `~/.cache/bac/bac-imu-view/`; after that the tool works offline.

## 2. Run

Start the GDS first, as described in `ground/README.md` of bac-software. Then run:

```bash
bac-imu-view
```

The page opens on `http://127.0.0.1:8050/`. If the GDS runs on another machine or port, pass its web address:

```bash
bac-imu-view --gds http://192.168.1.20:5000
```

`--demo` shows simulated data, so you can check the page without a board. `--model` takes another `.glb`. `--host` with anything other than localhost opens the page and the telemetry to the network, without a login.

## 3. Use

1. Lay the board flat, front edge toward you, and press **Z** to zero it. The model also starts flat at the first sample.
2. Tilt the board. If the model tilts about the wrong axis, press **M** until it matches: it turns the assumed chip mounting in 90° steps. If tilts come out mirrored, press **F** for a chip on the bottom side.
3. The browser remembers the mounting, so it only needs setting once.

| Key | Action |
| :-- | :-- |
| Z | Zero: the current pose becomes flat |
| M | Chip mounting, rotated in 90° steps |
| F | Chip on the bottom side |
| S | Smoothing on or off |
| B | Background: dark, green screen, light |
| R | Reset the camera |
| H | Hide the panel and key hints, for filming |

Drag to orbit the camera and scroll to zoom.

## 4. How It Works

- **Polling:** the page polls the GDS's REST endpoints `/session`, `/dictionary/channels` and `/channels` five times a second.
- **The local server:** the GDS sends no CORS headers, so `bac-imu-view` puts the page and the GDS behind one origin. It forwards only those three read-only endpoints, never commands.
- **Smoothing:** housekeeping goes down once a second, so the model eases toward each new sample and trails the board by about a second.
- **No compass needed:** after a zero, the view shows the rotation relative to that pose in the chip's own frame. Only the chip's mounting matters, not where north is.
- **Materials:** KiCad exports component materials without metal or roughness values, which glTF reads as fully metallic and rough, so dark parts render black. The page treats those materials as plastic and keeps only gold- and copper-colored ones metallic. The ENIG layer brings its own values and stays as exported.

## 5. Files

- **`bac-sbc-cm5-carrier-board-v2r2.glb`:** the CM5 carrier v2r2, exported from KiCad on 2026-12-04, with the pads set to ENIG gold. In the cache, checked by its SHA-256 (`src/bac_imu_view/model.py`).
- **`src/bac_imu_view/static/vendor/`:** three.js r170 (MIT, `LICENSE-three.txt`), bundled so the page works offline.
- **`src/bac_imu_view/static/fonts/`:** IBM Plex Mono and Nunito Sans (SIL OFL 1.1, license files alongside), from bac-design.

## 6. Version History

| Version | Date | Change |
| :-- | :-- | :-- |
| 0.2.0 | 2026-12-26 | On `bac-common`: standard flags, error messages and exit codes. The board model leaves the package and is downloaded once from the v2r2 release; it shows v2r2 now, the one before was a draft from 2026-11-23. A port in use and a bad GDS address give a clear error. |
| 0.1.0 | 2026-11-23 | First version, for the CM5 carrier video. The GDS proxy with a whitelist of three read-only endpoints, the three.js page with zero, mounting, smoothing and background keys, and the CM5 carrier v2 model with ENIG. Demo mode. 8 tests. |

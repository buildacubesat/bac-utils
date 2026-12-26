# bac-imu-view – To-Do

Updated 2026-12-26 (v0.2.0). Built for the CM5 carrier video and used there as it is. Nothing here is urgent.

## Roadmap

- [ ] **Make it a general-purpose tool.** Today it knows one board and one set of channels. Ideas:
    - any `.glb` board model, picked on the command line or in the page;
    - the channel names configurable, not hard-wired to `hkCollector.imuQuatW/X/Y/Z`;
    - the quaternion's fixed-point scale configurable, not fixed at Q14;
    - other attitude sources besides the GDS, for example the CSP path once attitude travels between nodes;
    - a choice of what to plot next to the model (rates, temperatures).

## Correctness

- [ ] **Chip mounting is set by hand** (M and F keys). Once a board's BNO086 placement is known, ship it as the board's default.
- [ ] **Not yet tested against the board.** It was tested against a fake GDS that serves the same endpoints (`/session`, `/dictionary/channels`, `/channels`) and in demo mode; the first run on the board is at the video shoot.

## Tests

- [ ] Only the server is covered (whitelist, path handling, config, model download). The page's math – zeroing, mounting, smoothing – has no tests.

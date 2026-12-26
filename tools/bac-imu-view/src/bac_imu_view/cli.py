# SPDX-License-Identifier: MIT
"""Serve the 3D page and forward read-only requests to the F Prime GDS.

The GDS sends no CORS headers, so the page can't read it from another origin.
This server puts both behind one origin: the page and its files at /, and a
small whitelist of GDS GET endpoints under /gds/. It never forwards commands.
"""

from __future__ import annotations

import json
import mimetypes
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from bac_common import cli as bac_cli
from bac_common import ui
from bac_common.errors import BacError, UsageError

from . import TOOL_NAME, __version__
from .model import cached_model, download_model

STATIC = Path(__file__).parent / "static"

# Only what the page needs: a session key, the channel dictionary, new channel values.
GDS_PATHS = {"session", "dictionary/channels", "channels"}

mimetypes.add_type("model/gltf-binary", ".glb")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("font/ttf", ".ttf")


def make_handler(gds: str, model: Path, demo: bool):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # quiet: the page polls several times a second
            pass

        def send_bytes(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            url = urllib.parse.urlsplit(self.path)
            path = url.path

            if path == "/config.json":
                cfg = {"demo": demo, "gds": gds}
                self.send_bytes(200, json.dumps(cfg).encode(), "application/json")
                return

            if path.startswith("/gds/"):
                self.forward(path[len("/gds/") :], url.query)
                return

            if path in ("/", "/index.html"):
                file = STATIC / "index.html"
            elif path == "/model.glb":
                file = model
            else:
                file = (STATIC / path.lstrip("/")).resolve()
                if STATIC.resolve() not in file.parents:
                    self.send_bytes(404, b"not found", "text/plain")
                    return

            if not file.is_file():
                self.send_bytes(404, b"not found", "text/plain")
                return
            ctype = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            self.send_bytes(200, file.read_bytes(), ctype)

        def forward(self, gds_path: str, query: str) -> None:
            if gds_path not in GDS_PATHS:
                self.send_bytes(403, b"not forwarded", "text/plain")
                return
            target = f"{gds}/{gds_path}" + (f"?{query}" if query else "")
            try:
                with urllib.request.urlopen(target, timeout=3) as resp:
                    body = resp.read()
                    ctype = resp.headers.get("Content-Type", "application/json")
                self.send_bytes(200, body, ctype)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                msg = json.dumps({"error": f"GDS not reachable at {gds}: {exc}"}).encode()
                self.send_bytes(502, msg, "application/json")

    return Handler


def main() -> None:
    bac_cli.run(_main)


def _main(argv: list[str], debug: bool) -> int:
    parser = bac_cli.make_parser(
        TOOL_NAME,
        __version__,
        "Show the CM5 carrier's orientation live in the browser, read from the F Prime GDS.",
        examples=[
            "bac-imu-view",
            "bac-imu-view --gds http://192.168.1.20:5000",
            "bac-imu-view --demo --model my-board.glb",
        ],
        init=False,
        dry_run=False,
        env_file=False,
        config=False,
    )
    parser.add_argument(
        "--gds", metavar="URL", default="http://127.0.0.1:5000", help="GDS address (default: %(default)s)"
    )
    parser.add_argument("--host", default="127.0.0.1", help="address to serve the page on (default: %(default)s)")
    parser.add_argument("--port", type=int, default=8050, help="port (default: %(default)s)")
    parser.add_argument("--model", metavar="GLB", type=Path, help="board model (default: the CM5 carrier v2r2)")
    parser.add_argument("--demo", action="store_true", help="simulated orientation instead of the GDS")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    args = parser.parse_args(argv)

    gds = args.gds.rstrip("/")
    if not gds.startswith(("http://", "https://")):
        raise UsageError(f"Not a web address: {args.gds}", "Use the form http://127.0.0.1:5000.")
    if args.model and not args.model.expanduser().is_file():
        raise UsageError(f"Model not found: {args.model}")

    ui.opening(TOOL_NAME, __version__, "Live 3D view of the board's orientation.")
    model = args.model.expanduser() if args.model else cached_model()
    if not model.is_file():
        with ui.spinner("Downloading the board model (23 MB, once)"):
            download_model()
        ui.ok(f"Board model saved to {ui.path(model)}")

    try:
        server = ThreadingHTTPServer((args.host, args.port), make_handler(gds, model, args.demo))
    except (OSError, OverflowError) as exc:
        raise BacError(f"Cannot serve on {args.host}:{args.port}: {exc}", "Pick another port with --port.") from exc
    if args.host not in ("127.0.0.1", "localhost"):
        ui.warn("The page and the GDS telemetry are open to the network; there is no login.")
    page = f"http://{args.host}:{server.server_address[1]}/"
    ui.fields([("Page", page), ("Data", "demo" if args.demo else gds), ("Model", model.name)])
    ui.dim("Ctrl+C stops it.")
    if not args.no_browser:
        webbrowser.open(page)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    main()

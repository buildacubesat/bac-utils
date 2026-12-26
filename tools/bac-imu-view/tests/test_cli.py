# SPDX-License-Identifier: MIT
"""The server forwards only the whitelisted GDS reads and serves nothing outside static/."""

import hashlib
import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from bac_imu_view import TOOL_NAME, __version__, model
from bac_imu_view.cli import _main, make_handler

from bac_common.errors import BacError
from bac_common.testing import assert_standard_flags, invoke


class FakeGds(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = json.dumps({"path": self.path}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture
def glb(tmp_path):
    path = tmp_path / "board.glb"
    path.write_bytes(b"glTF")
    return path


@pytest.fixture
def view(glb):
    gds, gds_url = serve(FakeGds)
    app, app_url = serve(make_handler(gds_url, glb, demo=False))
    yield app_url, gds_url
    app.shutdown()
    gds.shutdown()


def get(url):
    with urllib.request.urlopen(url, timeout=5) as resp:
        return resp.status, resp.read()


def status(url):
    try:
        return get(url)[0]
    except urllib.error.HTTPError as exc:
        return exc.code


def test_forwards_whitelisted_reads(view):
    app_url, _ = view
    code, body = get(f"{app_url}/gds/channels?session=abc&limit=5")
    assert code == 200
    assert json.loads(body)["path"] == "/channels?session=abc&limit=5"


@pytest.mark.parametrize("path", ["commands/cmdDisp.CMD_NO_OP", "upload/files", "dictionary/commands"])
def test_refuses_everything_else(view, path):
    app_url, _ = view
    assert status(f"{app_url}/gds/{path}") == 403


def test_config_reports_the_gds(view):
    app_url, gds_url = view
    code, body = get(f"{app_url}/config.json")
    assert code == 200
    assert json.loads(body) == {"demo": False, "gds": gds_url}


def test_serves_page_and_model(view):
    app_url, _ = view
    assert status(f"{app_url}/") == 200
    assert get(f"{app_url}/model.glb")[1] == b"glTF"


def test_no_files_outside_static(view):
    app_url, _ = view
    for path in ("/../server.py", "/vendor/../../server.py", "/%2e%2e/server.py"):
        assert status(app_url + path) == 404


def test_unreachable_gds_is_a_502(glb):
    app, app_url = serve(make_handler("http://127.0.0.1:9", glb, demo=False))
    try:
        assert status(f"{app_url}/gds/session") == 502
    finally:
        app.shutdown()


def test_standard_flags():
    assert_standard_flags(_main, TOOL_NAME, __version__)


def test_bad_arguments_exit_2(tmp_path):
    assert invoke(_main, ["--model", str(tmp_path / "none.glb")]).exit_code == 2
    assert invoke(_main, ["--gds", "localhost:5000"]).exit_code == 2


def test_port_in_use(glb, view):
    port = view[0].rsplit(":", 1)[1]
    result = invoke(_main, ["--model", str(glb), "--port", port, "--no-browser"])
    assert result.exit_code == 1
    assert "--port" in result.stderr


def test_model_is_downloaded_into_the_cache(tmp_path, glb, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    saved = model.download_model(glb.as_uri(), hashlib.sha256(b"glTF").hexdigest())
    assert saved == model.cached_model()
    assert saved.read_bytes() == b"glTF"


@pytest.mark.parametrize("source", ["altered", "missing"])
def test_failed_download_leaves_nothing(tmp_path, glb, monkeypatch, source):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    url = glb.as_uri() if source == "altered" else (tmp_path / "none.glb").as_uri()
    with pytest.raises(BacError) as exc:
        model.download_model(url, "0" * 64)
    assert "--model" in exc.value.detail
    assert list(model.cache_dir().iterdir()) == []

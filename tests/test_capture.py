"""Capture against a small local server: HTTP errors must not be screenshotted as pages."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from regress.capture.shoot import capture_target
from regress.config import DEFAULT_BUFFER, RunConfig, Target

STATUS = {"/": 200, "/old": 200, "/broken": 500, "/linked-broken": 500}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(STATUS.get(self.path, 404))
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        links = '<a href="/dead">x</a><a href="/linked-broken">y</a>'
        self.wfile.write(f"<html><head></head><body>{self.path}{links}</body></html>".encode())


@pytest.fixture(scope="module")
def base_url():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def capture(tmp_path, base_url, features, crawl=False, **cap):
    (tmp_path / "pages.yaml").write_text(json.dumps({"crawl": {"enabled": crawl}, "features": features}))
    target = Target("stable", "url", base_url=base_url, label="s")
    cfg = RunConfig("x", tmp_path, {"capture": {"settle_ms": 0, **cap}}, "url", [target], DEFAULT_BUFFER, {},
                    [{"name": "d", "width": 400, "height": 300}], tmp_path)
    res = capture_target(cfg, target, tmp_path, do_seed=False, log=lambda *_: None)
    return {p["feature"]: p["url"] for p in res["pages"]}, res["missing"], {e["feature"] for e in res["errors"]}


def test_http_errors(tmp_path, base_url):
    got, missing, errors = capture(tmp_path, base_url, {
        "moved": {"routes": ["/gone", "/old"]},  # 404 on the newer route: fall back to the older one
        "absent": {"routes": ["/gone"]},
        "broken": {"routes": ["/broken"]},
    })
    assert got == {"moved": "/old"}
    assert missing == ["absent"]
    assert errors == {"broken"}


def test_client_nav_does_not_hide_a_broken_first_page(tmp_path, base_url):
    got, _, errors = capture(tmp_path, base_url, {"broken": {"routes": ["/broken"]}, "home": {"routes": ["/"]}},
                             client_nav=True)
    assert got == {"home": "/"} and errors == {"broken"}


def test_accept_status(tmp_path, base_url):
    features = {"spa": {"routes": ["/deep"]}}
    assert capture(tmp_path, base_url, features, accept_status=[404])[0] == {"spa": "/deep"}
    features["spa"]["accept_status"] = [404]
    assert capture(tmp_path, base_url, features)[0] == {"spa": "/deep"}


def test_crawler_skips_dead_links_but_reports_broken_ones(tmp_path, base_url):
    got, _, errors = capture(tmp_path, base_url, {"home": {"routes": ["/"]}}, crawl=True)
    assert got == {"home": "/"} and errors == {"auto_linked-broken"}

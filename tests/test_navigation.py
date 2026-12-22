"""Slow pages and apps served under a sub-path."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from regress.capture.shoot import capture_target
from regress.config import DEFAULT_BUFFER, RunConfig, Target

LINKS = '<a href="/app/linked">in</a><a href="/outside">out</a>'
PAGES = {"/": "root", "/app/": "home" + LINKS, "/app/users": "users", "/app/linked": "linked",
         "/outside": "outside", "/login": "login", "/slow": "slow"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/slow":
            time.sleep(3)
        try:
            if self.path == "/app/private":
                self.send_response(302)
                self.send_header("Location", "/login")
                self.end_headers()
                return
            self.send_response(200 if self.path in PAGES else 404)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(f"<html><head></head><body>{PAGES.get(self.path)}</body></html>".encode())
        except (BrokenPipeError, ConnectionResetError):
            pass


@pytest.fixture(scope="module")
def host():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def capture(tmp_path, base_url, pages, **cap):
    (tmp_path / "pages.yaml").write_text(json.dumps(pages))
    target = Target("stable", "url", base_url=base_url, label="s")
    cfg = RunConfig("x", tmp_path, {"capture": {"settle_ms": 0, "timeout_ms": 1500, **cap}}, "url", [target],
                    DEFAULT_BUFFER, {}, [{"name": "d", "width": 400, "height": 300}], tmp_path)
    res = capture_target(cfg, target, tmp_path, do_seed=False, log=lambda *_: None)
    return {p["feature"]: p["url"] for p in res["pages"]}, res["missing"], {e["feature"] for e in res["errors"]}


def test_slow_page_is_an_error_and_the_run_continues(tmp_path, host):
    got, _, errors = capture(tmp_path, host, {
        "crawl": {"enabled": False}, "features": {"slow": {"routes": ["/slow"]}, "home": {"routes": ["/"]}}})
    assert got == {"home": "/"} and errors == {"slow"}


def test_slow_crawled_page_is_reported(tmp_path, host):
    _, _, errors = capture(tmp_path, host, {"crawl": {"start": ["/slow"]}, "features": {}})
    assert errors == {"auto_slow"}


@pytest.mark.parametrize("client_nav", [False, True])
def test_app_under_a_sub_path(tmp_path, host, client_nav):
    got, missing, errors = capture(tmp_path, host + "/app", {
        "crawl": {"start": ["/"]},
        "features": {
            "home": {"routes": ["/"], "client_nav": False},
            "users": {"routes": ["/users"]},
            "login": {"routes": ["/private"], "client_nav": False},  # redirects out of the app
            "goto": {"routes": ["/"], "client_nav": False, "actions": [{"goto": "/users"}]},
        }}, client_nav=client_nav)
    assert got == {"home": "/", "users": "/users", "goto": "/", "auto_linked": "/linked"}
    assert missing == ["login"] and not errors
    shots = tmp_path / "screenshots"
    assert (shots / "goto/s.png").read_bytes() != (shots / "home/s.png").read_bytes()

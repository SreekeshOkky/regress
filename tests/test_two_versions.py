"""Capture two small servers and compare: does the whole run pass or fail as it should?"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from regress.capture.shoot import capture_target
from regress.compare.report import compare_run
from regress.config import DEFAULT_BUFFER, RunConfig, Target

DESKTOP = {"name": "d", "width": 500, "height": 300}
MOBILE = {"name": "m", "width": 300, "height": 300}


@pytest.fixture
def serve():
    servers = []

    def start(status: dict, links: str = "") -> str:
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                code = status.get(self.path, 404)
                self.send_response(code)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                body = f"error {code}" if code >= 400 else f"ok {links}"
                self.wfile.write(f"<html><head></head><body>{body}</body></html>".encode())

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return f"http://127.0.0.1:{srv.server_port}"

    yield start
    for srv in servers:
        srv.shutdown()


def regress(tmp_path, stable, new, features, crawl=False, viewports=(DESKTOP,), **kw):
    (tmp_path / "pages.yaml").write_text(json.dumps({"crawl": {"enabled": crawl}, "features": features}))
    targets = [Target(n, "url", base_url=u, label=n) for n, u in (("stable", stable), ("new", new))]
    cfg = RunConfig("x", tmp_path, {"capture": {"settle_ms": 0}}, "url", targets, DEFAULT_BUFFER, {},
                    list(viewports), tmp_path)
    for target in targets:
        capture_target(cfg, target, tmp_path, do_seed=False, log=lambda *_: None)
    s = compare_run(tmp_path, "stable", "new", cfg.buffer_for, {"app": "x", "mode": "url", "buffer": DEFAULT_BUFFER},
                    log=lambda *_: None, **kw)
    return s["ok"], {r["feature"]: r["status"] for r in s["results"]}, len(s["results"])


FEATURES = {"home": {"routes": ["/"]}, "users": {"routes": ["/users"]}}


def test_page_that_starts_returning_404_fails(tmp_path, serve):
    stable, new = serve({"/": 200, "/users": 200}), serve({"/": 200})
    assert regress(tmp_path, stable, new, FEATURES)[:2] == (False, {"home": "passed", "users": "error"})
    allowed = compare_run(tmp_path, "stable", "new", lambda f: DEFAULT_BUFFER,
                          {"app": "x", "mode": "url", "buffer": DEFAULT_BUFFER}, log=lambda *_: None,
                          allow_removed=["users"])
    assert allowed["ok"] and {r["status"] for r in allowed["results"]} == {"passed", "removed"}


def test_crawled_page_that_starts_returning_404_fails(tmp_path, serve):
    link = '<a href="/users">users</a>'
    stable, new = serve({"/": 200, "/users": 200}, link), serve({"/": 200}, link)
    assert regress(tmp_path, stable, new, {"home": {"routes": ["/"]}}, crawl=True)[:2] == (
        False, {"home": "passed", "auto_users": "error"})


def test_broken_new_route_is_not_hidden_by_the_old_one(tmp_path, serve):
    stable, new = serve({"/v1": 200}), serve({"/v2": 500, "/v1": 200})
    assert regress(tmp_path, stable, new, {"p": {"routes": ["/v2", "/v1"]}})[:2] == (False, {"p": "error"})


def test_moved_page_is_still_compared(tmp_path, serve):
    stable, new = serve({"/v1": 200}), serve({"/v2": 200})
    assert regress(tmp_path, stable, new, {"p": {"routes": ["/v2", "/v1"]}})[:2] == (True, {"p": "passed"})


def test_http_error_reached_through_an_action_fails(tmp_path, serve):
    status = {"/": 200, "/bad": 500}
    features = {"p": {"routes": ["/"], "actions": [{"goto": "/bad"}]}}
    assert regress(tmp_path, serve(status), serve(status), features)[:2] == (False, {"p": "error"})


def test_one_row_per_page_and_viewport(tmp_path, serve):
    stable, new = serve({"/": 200, "/users": 200}), serve({"/": 200, "/users": 500})
    ok, rows, count = regress(tmp_path, stable, new, FEATURES, viewports=(DESKTOP, MOBILE))
    assert not ok and count == 4
    assert rows == {"home@d": "passed", "home@m": "passed", "users@d": "error", "users@m": "error"}

"""Breadth-first crawl of same-origin links after login.

Concrete URLs are folded into templates (/sites/3f2a...-uuid -> /sites/:id) so each
kind of page is visited (and later screenshotted) once.
"""

from __future__ import annotations

import fnmatch
import re
from urllib.parse import urljoin, urlparse

from playwright.sync_api import TimeoutError as PlaywrightTimeout

from .browser import Session

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_NUM = re.compile(r"^\d+$")
_HEX = re.compile(r"^[0-9a-f]{16,}$", re.I)


def templatize(path: str) -> str:
    segs = []
    for seg in path.strip("/").split("/"):
        segs.append(":id" if seg and (_UUID.match(seg) or _NUM.match(seg) or _HEX.match(seg)) else seg)
    return "/" + "/".join(s for s in segs if s)


def auto_key(template: str) -> str:
    """Feature key of a crawled page that pages.yaml does not list."""
    return "auto_" + (template.strip("/").replace("/", "_").replace(":", "") or "root")


def route_regex(route: str) -> re.Pattern:
    parts = []
    for seg in route.strip("/").split("/"):
        if not seg:
            continue
        parts.append(r"([^/]+)" if seg.startswith(":") else re.escape(seg))
    return re.compile("^/" + "/".join(parts) + "/?$")


def crawl(session: Session, settings: dict, log=print) -> dict[str, str]:
    """Return {template: first concrete path seen}."""
    if not settings.get("enabled", True):
        return {}
    page = session.page
    origin = urlparse(session.target.base_url)
    excludes = settings.get("exclude", [])
    max_pages = settings.get("max_pages", 40)
    queue = list(settings.get("start", ["/"]))
    seen_templates: dict[str, str] = {}
    tried: set[str] = set()
    dead: set[str] = set()
    visited = 0

    while queue and visited < max_pages:
        path = queue.pop(0)
        tpl = templatize(path)
        if path in tried or tpl in seen_templates or any(fnmatch.fnmatch(path, ex) for ex in excludes):
            continue
        tried.add(path)
        try:
            page.goto(session.url(path))
            session.settle()
        except PlaywrightTimeout:
            log(f"  crawl: {path} timed out")
            seen_templates.setdefault(tpl, path)  # retried, and reported if it fails again, at capture
            continue
        except Exception as exc:  # noqa: BLE001
            log(f"  crawl: {path} failed ({exc.__class__.__name__})")
            continue
        visited += 1
        if session.http_error() in (404, 410):
            log(f"  crawl: {path} is a dead link (HTTP {session.status})")
            dead.add(tpl)
            continue  # other links of the same template may still work
        landed = session.path()
        seen_templates.setdefault(tpl, path)
        if landed is not None:
            seen_templates.setdefault(templatize(landed), landed)
        hrefs = page.eval_on_selector_all(
            settings.get("link_selector", "a[href]"), "els => els.map(e => e.getAttribute('href'))"
        )
        for href in hrefs:
            if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
                continue
            url = urlparse(urljoin(page.url, href))
            if url.netloc != origin.netloc:
                continue
            target = session.relative(url.path)
            if target is not None and templatize(target) not in seen_templates:
                queue.append(target)
    session.not_found |= {auto_key(t) for t in dead - set(seen_templates)}
    log(f"  crawl: {len(seen_templates)} page templates from {visited} visits")
    return seen_templates

"""Turn pages.yaml + crawl results into the list of pages to screenshot for one version.

Pages are keyed by *feature* (e.g. `ledger`), not URL, because routes move between
releases (Nirman: /ledger -> /sites/:siteId). Each feature lists candidate routes;
the first one that exists (no 404/410, no redirect elsewhere) wins for that version. Any
other failure, such as a 500 or a timeout, is an error: an older route must not hide it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..seed import SeedError, render
from .browser import Session
from .crawler import auto_key, route_regex, templatize


@dataclass
class PageSpec:
    feature: str
    url: str
    route: str
    actions: list = field(default_factory=list)
    masks: list = field(default_factory=list)
    hide: list = field(default_factory=list)
    client_nav: bool | None = None
    accept_status: list = field(default_factory=list)


def resolve_params(params_cfg: dict, seed_ctx: dict, crawled: dict[str, str]) -> dict[str, str]:
    params: dict[str, str] = {}
    for name, expr in (params_cfg or {}).items():
        try:
            params[name] = str(render(expr, seed_ctx))
        except SeedError:
            pass  # filled from crawl below if possible
    return params


def _fill(route: str, params: dict[str, str], crawled: dict[str, str]) -> str | None:
    if ":" not in route:
        return route
    out = []
    for seg in route.strip("/").split("/"):
        if seg.startswith(":"):
            name = seg[1:]
            if name not in params:
                # Fall back to a concrete value seen while crawling.
                rx = route_regex(route)
                hit = next((rx.match(p) for p in crawled.values() if rx.match(p)), None)
                if not hit:
                    return None
                names = [s[1:] for s in route.strip("/").split("/") if s.startswith(":")]
                for n, v in zip(names, hit.groups()):
                    params.setdefault(n, v)
            out.append(params[name])
        else:
            out.append(seg)
    return "/" + "/".join(out)


def build(session: Session, pages_cfg: dict, seed_ctx: dict, crawled: dict[str, str],
          only: list[str] | None = None, log=print) -> tuple[list[PageSpec], list[str], list[dict]]:
    """Returns (pages to capture, features unavailable in this version, features that errored)."""
    params = resolve_params(pages_cfg.get("params"), seed_ctx, crawled)
    specs: list[PageSpec] = []
    missing: list[str] = []
    errors: list[dict] = []
    covered_templates: set[str] = set()
    features = pages_cfg.get("features") or {}

    for key, feat in features.items():
        feat = feat or {}
        routes = feat.get("routes") or [feat.get("route", f"/{key}")]
        for r in routes:
            covered_templates.add(templatize(_fill(r, dict(params), crawled) or r))
        if only and key not in only:
            continue
        chosen = None
        failure = None
        not_found = False
        for route in routes:
            url = _fill(route, params, crawled)
            if not url:
                continue
            try:
                session.open(url, feat.get("client_nav"))
            except Exception as exc:  # noqa: BLE001 - one bad page must not abort the run
                log(f"  {key}: {url} failed ({exc.__class__.__name__})")
                failure = {"feature": key, "url": url, "error": str(exc)[:300]}
                break
            status = session.http_error(feat.get("accept_status"))
            if status in (404, 410):
                log(f"  {key}: {url} returned HTTP {status}")
                not_found = True
                continue
            if status:
                log(f"  {key}: {url} returned HTTP {status}")
                failure = {"feature": key, "url": url, "error": f"HTTP {status} at {url}"}
                break
            landed = session.path()
            if feat.get("accept_redirect") or (landed is not None and landed.rstrip("/") == url.rstrip("/")):
                chosen = PageSpec(key, url, route, feat.get("actions", []), feat.get("masks", []), feat.get("hide", []), feat.get("client_nav"),
                                  feat.get("accept_status", []))
                break
        if chosen:
            specs.append(chosen)
        elif failure:
            errors.append(failure)
        else:
            missing.append(key)
            if not_found:
                session.not_found.add(key)
            log(f"  {key}: not available in this version (routes {routes})")

    # Pages the crawler found that pages.yaml does not know about.
    if pages_cfg.get("include_unmapped", True) and not only:
        for tpl, concrete in sorted(crawled.items()):
            if tpl in covered_templates:
                continue
            specs.append(PageSpec(auto_key(tpl), concrete, tpl))
    return specs, missing, errors

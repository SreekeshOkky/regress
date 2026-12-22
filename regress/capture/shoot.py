"""Capture one version: login -> (seed) -> discover pages -> screenshot each feature.

Output: <run>/screenshots/<feature>/<version_label>.png plus <run>/pages/<label>.json
"""

from __future__ import annotations

import json
from pathlib import Path

from ..config import RunConfig, Target, load_yaml
from ..seed import run_hooks, run_seed
from . import crawler, manifest
from .browser import Session, run_step, screenshot


def feature_dir(feature: str, viewport: dict, multi: bool) -> str:
    return f"{feature}@{viewport['name']}" if multi else feature


def capture_target(cfg: RunConfig, target: Target, run_dir: Path, do_seed: bool,
                   headless: bool = True, log=print) -> dict:
    pages_cfg = load_yaml(cfg.app_dir / cfg.profile.get("pages", "pages.yaml"))
    result = {"label": target.label, "target": target.name, "base_url": target.base_url,
              "ref": target.ref, "sha": target.extra.get("sha"), "pages": [], "missing": [], "errors": []}
    with Session(cfg, target, headless=headless) as session:
        log(f"==> [{target.label}] login as {target.username or '(anonymous)'}")
        session.login()

        seed_ctx: dict = {}
        if do_seed and cfg.profile.get("seed"):
            api = target.api_base_url
            if not api:
                raise SystemExit(f"{target.name}: api_base_url is needed to seed")
            log(f"==> [{target.label}] seeding via {api}")
            seed_ctx = run_seed(cfg.app_dir / cfg.profile["seed"], api, session.token(),
                                run_tag=cfg.profile.get("run_tag", ""), log=log)
            if cfg.profile.get("post_seed_hooks"):
                log(f"==> [{target.label}] post-seed hooks (aggregation)")
                run_hooks(cfg.profile["post_seed_hooks"], api, session.token(), seed_ctx, log=log)
            (run_dir / "seed").mkdir(parents=True, exist_ok=True)
            (run_dir / "seed" / f"{target.label}.json").write_text(json.dumps(seed_ctx, indent=1, default=str))
            session.page.reload()
            session.settle()

        log(f"==> [{target.label}] discovering pages")
        extra = session.hooks.discover(session.page, target.base_url) if session.hooks and hasattr(session.hooks, "discover") else []
        crawl_cfg = dict(pages_cfg.get("crawl") or {})
        crawl_cfg["start"] = list(crawl_cfg.get("start", ["/"])) + list(extra or [])
        crawled = crawler.crawl(session, crawl_cfg, log=log)
        specs, missing, errors = manifest.build(session, pages_cfg, seed_ctx, crawled, only=cfg.features, log=log)
        result["missing"] = missing
        result["not_found"] = sorted(session.not_found)

        global_masks = cfg.profile.get("masks", []) + pages_cfg.get("masks", [])
        global_hide = cfg.profile.get("hide", []) + pages_cfg.get("hide", [])
        multi = len(cfg.viewports) > 1
        # Same keys as the screenshots, so a failure is matched with the other version's page.
        result["errors"] += [{**err, "feature": feature_dir(err["feature"], vp, multi)}
                             for err in errors for vp in cfg.viewports]
        for vp in cfg.viewports:
            session.page.set_viewport_size({"width": vp["width"], "height": vp["height"]})
            for spec in specs:
                key = feature_dir(spec.feature, vp, multi)
                out = run_dir / "screenshots" / key / f"{target.label}.png"
                try:
                    session.open(spec.url, spec.client_nav)
                    if status := session.http_error(spec.accept_status):
                        raise RuntimeError(f"HTTP {status} at {spec.url}")
                    for step in spec.actions:
                        run_step(session.page, step, url=session.url)
                    if session.hooks and hasattr(session.hooks, "prepare"):
                        session.hooks.prepare(session.page, spec.feature)
                    if spec.actions:
                        session.settle()
                    if status := session.http_error(spec.accept_status):  # actions can navigate
                        raise RuntimeError(f"HTTP {status} at {session.page.url}")
                    screenshot(session.page, out, global_masks + spec.masks, global_hide + spec.hide)
                    result["pages"].append({"feature": key, "url": spec.url, "route": spec.route,
                                            "file": str(out.relative_to(run_dir))})
                    log(f"  shot {key:<28} {spec.url}")
                except Exception as exc:  # noqa: BLE001
                    result["errors"].append({"feature": key, "url": spec.url, "error": str(exc)[:300]})
                    log(f"  FAILED {key}: {exc}")
    (run_dir / "pages").mkdir(parents=True, exist_ok=True)
    (run_dir / "pages" / f"{target.label}.json").write_text(json.dumps(result, indent=2))
    return result

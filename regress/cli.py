"""Command line entry point.

  python -m regress run      -c config/x.yaml [--stable REF|URL] [--new REF|URL] [buffer flags]
  python -m regress compare  -c config/x.yaml --run runs/<id> [buffer flags]   # re-diff, no recapture
  python -m regress discover -c config/x.yaml [--target stable]                 # list pages found
"""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

from .config import RunConfig, load_run_config


def _add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("-c", "--config", required=True, help="run config YAML (config/*.yaml)")
    p.add_argument("--mode", choices=["git", "url"], help="override config mode")
    p.add_argument("--stable", help="stable git ref (git mode) or base URL (url mode)")
    p.add_argument("--new", help="new git ref (git mode) or base URL (url mode)")
    p.add_argument("--features", help="comma-separated feature keys to limit the run")
    b = p.add_argument_group("buffer")
    b.add_argument("--color-threshold", type=float, dest="color_threshold")
    b.add_argument("--max-mismatch-pct", type=float, dest="max_mismatch_pct")
    b.add_argument("--max-band-mismatch-pct", type=float, dest="max_band_mismatch_pct")
    b.add_argument("--shift-px", type=int, dest="shift_px")
    b.add_argument("--band-height", type=int, dest="band_height")


def _cfg(args) -> RunConfig:
    overrides = {k: getattr(args, k, None) for k in
                 ("mode", "stable", "new", "color_threshold", "max_mismatch_pct", "max_band_mismatch_pct", "shift_px", "band_height")}
    if getattr(args, "features", None):
        overrides["features"] = [f.strip() for f in args.features.split(",") if f.strip()]
    return load_run_config(args.config, overrides)


def _meta(cfg: RunConfig) -> dict:
    s, n = cfg.targets
    return {"app": cfg.app, "mode": cfg.mode, "buffer": cfg.buffer, "overrides": cfg.overrides,
            "stable_url": s.base_url if cfg.mode == "url" else s.ref,
            "new_url": n.base_url if cfg.mode == "url" else n.ref}


def _check_features(cfg: RunConfig, captured: set[str] = frozenset()) -> None:
    """A mistyped --features name would otherwise just capture nothing."""
    from .config import load_yaml

    known = load_yaml(cfg.app_dir / cfg.profile.get("pages", "pages.yaml")).get("features") or {}
    known = [*known, *sorted(captured - set(known))]
    unknown = [f for f in cfg.features or [] if f not in known]
    if unknown:
        raise SystemExit(f"Unknown feature(s): {', '.join(unknown)}. Known: {', '.join(known)}")


def cmd_run(args) -> int:
    from .capture.shoot import capture_target
    from .compare.report import compare_run

    cfg = _cfg(args)
    _check_features(cfg)
    run_dir = cfg.output_dir / datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)

    if cfg.mode == "git":
        from .provision import git_target as prov

        cache = prov.prepare(cfg)
    else:
        from .provision import url_target as prov

        prov.prepare(cfg)
        cache = None
    print(f"==> Run {run_dir.name}: {cfg.targets[0].label} vs {cfg.targets[1].label}")
    (run_dir / "config.json").write_text(json.dumps(
        {"config": str(args.config), **_meta(cfg), "labels": [t.label for t in cfg.targets]}, indent=2))

    for target in cfg.targets:
        do_seed = target.seed and not args.no_seed
        ctx = prov.provisioned(cfg, cache, target) if cfg.mode == "git" else prov.provisioned(cfg, target)
        with ctx:
            capture_target(cfg, target, run_dir, do_seed=do_seed, headless=not args.headed)

    print("==> Comparing")
    summary = compare_run(run_dir, cfg.targets[0].label, cfg.targets[1].label, cfg.buffer_for, _meta(cfg),
                          allow_removed=cfg.allow_removed)
    return _finish(run_dir, summary, args)


def cmd_compare(args) -> int:
    from .compare.report import compare_run

    cfg = _cfg(args)
    run_dir = Path(args.run)
    # Unlike `run`, crawled auto_* pages can be selected too: they are known by now.
    _check_features(cfg, {p.name.split("@")[0] for p in (run_dir / "screenshots").glob("*")})
    recorded = json.loads((run_dir / "config.json").read_text())
    labels = recorded["labels"]
    # Describe what was captured; only the buffer comes from the current config and flags.
    captured = {k: recorded[k] for k in ("app", "mode", "stable_url", "new_url") if k in recorded}
    summary = compare_run(run_dir, labels[0], labels[1], cfg.buffer_for, {**_meta(cfg), **captured},
                          only=cfg.features, allow_removed=cfg.allow_removed)
    return _finish(run_dir, summary, args)


def cmd_discover(args) -> int:
    """Log in to one target and print what the crawler + pages.yaml resolve to."""
    from .capture import crawler, manifest
    from .capture.browser import Session
    from .config import load_yaml

    cfg = _cfg(args)
    if cfg.mode == "git":
        raise SystemExit("discover works against a running app: use url mode (--mode url --stable http://...)")
    from .provision import url_target

    url_target.prepare(cfg)
    target = next(t for t in cfg.targets if t.name == args.target)
    pages_cfg = load_yaml(cfg.app_dir / cfg.profile.get("pages", "pages.yaml"))
    with Session(cfg, target, headless=not args.headed) as s:
        s.login()
        crawled = crawler.crawl(s, pages_cfg.get("crawl") or {})
        specs, missing, errors = manifest.build(s, pages_cfg, {}, crawled)
    print(json.dumps({"crawled": crawled, "features": [vars(x) for x in specs], "missing": missing, "errors": errors}, indent=2))
    return 0


def _finish(run_dir: Path, summary: dict, args) -> int:
    c = summary["counts"]
    print(f"\n==> {c['passed']} passed, {c['failed']} failed, {c['error']} errors, {c['missing']} missing, "
          f"{c['added']} added, {c['removed']} removed")
    print(f"    report:  {run_dir / 'report.html'}\n    summary: {run_dir / 'summary.json'}")
    if not summary["ok"]:
        print(f"    NOT OK:  {', '.join(summary['problems'])}")
    if getattr(args, "open", False):
        webbrowser.open((run_dir / "report.html").resolve().as_uri())
    return 0 if summary["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="regress", description="Visual regression between two app versions")
    sub = parser.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="provision/seed/capture both versions, then compare")
    _add_common(run)
    run.add_argument("--no-seed", action="store_true", help="skip API seeding")
    run.add_argument("--headed", action="store_true")
    run.add_argument("--open", action="store_true", help="open the report when done")
    run.set_defaults(func=cmd_run)

    cmp_ = sub.add_parser("compare", help="re-run the diff on an existing run (tune the buffer)")
    _add_common(cmp_)
    cmp_.add_argument("--run", required=True)
    cmp_.add_argument("--open", action="store_true")
    cmp_.set_defaults(func=cmd_compare)

    disc = sub.add_parser("discover", help="print pages found on a running app")
    _add_common(disc)
    disc.add_argument("--target", default="stable", choices=["stable", "new"])
    disc.add_argument("--headed", action="store_true")
    disc.set_defaults(func=cmd_discover)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

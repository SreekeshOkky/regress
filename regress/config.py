"""Load run configs (config/*.yaml) and app profiles (apps/<app>/profile.yaml).

Values may reference environment variables as ${env:VAR} or ${env:VAR:-default}, so
credentials for deployed URLs never need to live in a file.
"""

from __future__ import annotations

import copy
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
_ENV_RE = re.compile(r"\$\{env:([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")

DEFAULT_BUFFER = {
    # YIQ colour distance (0..1) above which a pixel counts as different.
    "color_threshold": 0.1,
    # Page passes when the mismatched share of pixels is at most this (percent).
    "max_mismatch_pct": 0.5,
    # ...and no single band has more than this share mismatched (percent of a full band), so a
    # small local change still fails however long the page is.
    "max_band_mismatch_pct": 1.0,
    # Content may move up to this many px (x and y) and still match: absorbs padding/margin shifts.
    "shift_px": 8,
    # Height of the horizontal bands that are aligned independently (px).
    "band_height": 120,
    # Drop isolated single mismatched pixels (anti-aliasing noise).
    "ignore_isolated": True,
}

DEFAULT_VIEWPORTS = [{"name": "desktop", "width": 1440, "height": 900}]


def expand_env(value: Any) -> Any:
    """Recursively replace ${env:VAR} / ${env:VAR:-default} in strings."""
    if isinstance(value, str):
        return _ENV_RE.sub(lambda m: os.environ.get(m.group(1), m.group(2) or ""), value)
    if isinstance(value, list):
        return [expand_env(v) for v in value]
    if isinstance(value, dict):
        return {k: expand_env(v) for k, v in value.items()}
    return value


def load_yaml(path: Path) -> dict:
    with open(path) as fh:
        return expand_env(yaml.safe_load(fh) or {})


def deep_merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


@dataclass
class Target:
    """One side of the comparison (stable or new)."""

    name: str  # "stable" / "new"
    kind: str  # "git" / "url"
    ref: str | None = None
    base_url: str | None = None
    api_base_url: str | None = None
    username: str | None = None
    password: str | None = None
    seed: bool = True
    extra: dict = field(default_factory=dict)
    label: str | None = None  # filled in once resolved (e.g. stable_0005aef)


@dataclass
class RunConfig:
    app: str
    app_dir: Path
    profile: dict
    mode: str
    targets: list[Target]
    buffer: dict
    overrides: dict
    viewports: list[dict]
    output_dir: Path
    features: list[str] | None = None  # restrict to these feature keys
    allow_removed: list[str] = field(default_factory=list)  # may answer 404 in the new version

    def buffer_for(self, feature: str) -> dict:
        return {**self.buffer, **(self.overrides.get(feature) or {})}


def load_profile(app: str) -> tuple[Path, dict]:
    app_dir = ROOT / "apps" / app
    profile_path = app_dir / "profile.yaml"
    if not profile_path.exists():
        raise SystemExit(f"No profile for app '{app}' at {profile_path}")
    return app_dir, load_yaml(profile_path)


def load_run_config(path: str | Path, cli_overrides: dict | None = None) -> RunConfig:
    raw = load_yaml(Path(path))
    cli_overrides = cli_overrides or {}
    app = raw.get("app") or raw.get("profile")
    if not app:
        raise SystemExit("Config needs `app: <name>` (a folder under apps/)")
    app_dir, profile = load_profile(app)
    mode = cli_overrides.get("mode") or raw.get("mode", "url")
    if mode not in ("git", "url"):
        raise SystemExit("mode must be 'git' or 'url'")

    targets: list[Target] = []
    for name in ("stable", "new"):
        spec = dict(raw.get("targets", {}).get(name) or {})
        if cli_overrides.get(name):
            key = "ref" if mode == "git" else "base_url"
            spec[key] = cli_overrides[name]
        if mode == "git":
            if not spec.get("ref"):
                raise SystemExit(f"targets.{name}.ref is required in git mode")
            git = profile.get("git", {})
            creds = git.get("credentials", {})
            targets.append(
                Target(
                    name=name,
                    kind="git",
                    ref=str(spec["ref"]),
                    base_url=spec.get("base_url") or git.get("base_url"),
                    api_base_url=spec.get("api_base_url") or git.get("api_base_url"),
                    username=spec.get("username") or creds.get("username"),
                    password=spec.get("password") or creds.get("password"),
                    seed=spec.get("seed", True),
                    extra=spec,
                )
            )
        else:
            if not spec.get("base_url"):
                raise SystemExit(f"targets.{name}.base_url is required in url mode")
            targets.append(
                Target(
                    name=name,
                    kind="url",
                    base_url=spec["base_url"].rstrip("/"),
                    api_base_url=(spec.get("api_base_url") or "").rstrip("/") or None,
                    username=spec.get("username"),
                    password=spec.get("password"),
                    seed=spec.get("seed", False),
                    label=spec.get("label"),
                    extra=spec,
                )
            )

    buffer = {**DEFAULT_BUFFER, **(profile.get("buffer") or {}), **(raw.get("buffer") or {})}
    for key in DEFAULT_BUFFER:
        if cli_overrides.get(key) is not None:
            buffer[key] = cli_overrides[key]
    out = Path(raw.get("output_dir", "runs"))
    if not out.is_absolute():
        out = ROOT / out
    features = cli_overrides.get("features") or raw.get("features")
    return RunConfig(
        app=app,
        app_dir=app_dir,
        profile=profile,
        mode=mode,
        targets=targets,
        buffer=buffer,
        overrides=raw.get("overrides") or {},
        viewports=raw.get("viewports") or profile.get("viewports") or DEFAULT_VIEWPORTS,
        output_dir=out,
        features=features,
        allow_removed=raw.get("allow_removed") or [],
    )

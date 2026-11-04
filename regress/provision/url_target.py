"""Deployed-URL targets (real use): nothing to provision, just label and check reachability."""

from __future__ import annotations

from contextlib import contextmanager
from urllib.parse import urlparse

import httpx

from ..config import RunConfig, Target


def prepare(cfg: RunConfig) -> None:
    for target in cfg.targets:
        if not target.label:
            host = urlparse(target.base_url).netloc.replace(":", "-")
            target.label = f"{target.name}_{host}"
        if not target.username or not target.password:
            print(f"!! {target.name}: no credentials set (username/password); login will be skipped")
    if cfg.targets[0].label == cfg.targets[1].label:
        cfg.targets[0].label += "_a"
        cfg.targets[1].label += "_b"


@contextmanager
def provisioned(cfg: RunConfig, target: Target):
    try:
        httpx.get(target.base_url, timeout=15, follow_redirects=True)
    except httpx.HTTPError as exc:
        raise SystemExit(f"{target.name}: cannot reach {target.base_url}: {exc}")
    yield None

"""Provision a version of the app from a git ref (demo / test mode).

clone once -> `git worktree add` the ref -> run the profile's `up` script in the
worktree -> wait until ready -> (caller seeds + captures) -> run `down`.
Versions are provisioned one after the other, so both use the same ports/origin.
"""

from __future__ import annotations

import os
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

from ..config import ROOT, RunConfig, Target


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def ensure_clone(cfg: RunConfig) -> Path:
    repo_url = cfg.profile.get("repo")
    if not repo_url:
        raise SystemExit(f"apps/{cfg.app}/profile.yaml needs `repo:` for git mode")
    cache = ROOT / ".cache" / "repos" / cfg.app
    if not (cache / ".git").exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        print(f"==> Cloning {repo_url}")
        subprocess.run(["git", "clone", "--quiet", repo_url, str(cache)], check=True)
    else:
        print(f"==> Fetching {repo_url}")
        _git("fetch", "--quiet", "--all", "--tags", cwd=cache)
    return cache


def resolve_ref(cache: Path, ref: str) -> str:
    """Resolve branch / tag / sha / HEAD~N (against the remote default branch) to a full sha."""
    # Remote first: the cache's own local branches are left over from the initial clone and
    # `git fetch` never moves them, so a plain `main` would resolve to an old commit.
    candidates = [f"refs/remotes/origin/{ref}", ref]
    if ref.startswith("HEAD"):
        candidates.insert(0, "origin/HEAD" + ref[4:])
    for cand in candidates:
        try:
            return _git("rev-parse", "--verify", f"{cand}^{{commit}}", cwd=cache)
        except subprocess.CalledProcessError:
            continue
    raise SystemExit(f"Cannot resolve git ref '{ref}'")


def ensure_worktree(cfg: RunConfig, cache: Path, sha: str) -> Path:
    wt = ROOT / ".work" / cfg.app / sha[:7]
    if not wt.exists():
        wt.parent.mkdir(parents=True, exist_ok=True)
        _git("worktree", "prune", cwd=cache)
        _git("worktree", "add", "--detach", "--force", str(wt), sha, cwd=cache)
    return wt


def _run_script(script: str, wt: Path, cfg: RunConfig, target: Target) -> None:
    path = (cfg.app_dir / script).resolve()
    env = {
        **os.environ,
        **{k: str(v) for k, v in (cfg.profile.get("git", {}).get("env") or {}).items()},
        "WORKTREE": str(wt),
        "REGRESS_USER": target.username or "",
        "REGRESS_PASS": target.password or "",
    }
    print(f"==> {path.name} ({target.label})")
    code = subprocess.run(["bash", str(path)], cwd=wt, env=env).returncode
    if code:
        raise SystemExit(f"{path.name} failed for {target.label} (exit {code}); see its output above")


def wait_ready(url: str, timeout_s: int = 300) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=5).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(3)
    raise SystemExit(f"App not ready at {url} after {timeout_s}s")


def prepare(cfg: RunConfig) -> Path:
    """Clone/fetch once and resolve labels for all targets."""
    cache = ensure_clone(cfg)
    for target in cfg.targets:
        sha = resolve_ref(cache, target.ref)
        target.extra["sha"] = sha
        target.label = f"{target.name}_{sha[:7]}"
    return cache


@contextmanager
def provisioned(cfg: RunConfig, cache: Path, target: Target):
    git_cfg = cfg.profile.get("git", {})
    wt = ensure_worktree(cfg, cache, target.extra["sha"])
    # Only the last version may stay up: both use the same ports.
    keep = os.environ.get("REGRESS_KEEP_UP") and target is cfg.targets[-1]
    down = git_cfg.get("down") if not keep else None
    try:
        _run_script(git_cfg.get("up", "up.sh"), wt, cfg, target)
        wait_ready(git_cfg.get("ready_url") or target.base_url, git_cfg.get("ready_timeout_s", 300))
        yield wt
    except BaseException:
        if down:
            try:
                _run_script(down, wt, cfg, target)
            except SystemExit as exc:  # must not replace the error that got us here
                print(f"!! {exc}")
        raise
    if down:
        _run_script(down, wt, cfg, target)

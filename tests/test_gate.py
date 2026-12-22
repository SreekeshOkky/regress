"""A run must not report success when it checked nothing, or checked the wrong thing."""

import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from regress import cli
from regress.compare.report import compare_run
from regress.config import DEFAULT_BUFFER, RunConfig, Target
from regress.provision import git_target
from regress.provision.git_target import resolve_ref

META = {"app": "x", "mode": "url", "buffer": DEFAULT_BUFFER}


def summarise(run: Path) -> dict:
    return compare_run(run, "a", "b", lambda f: DEFAULT_BUFFER, META, log=lambda *_: None)


def shot(run: Path, feature: str, *labels: str) -> None:
    d = run / "screenshots" / feature
    d.mkdir(parents=True)
    for label in labels:
        Image.new("RGB", (50, 50), "white").save(d / f"{label}.png")


def pages(run: Path, label: str, missing: list) -> None:
    (run / "pages").mkdir(exist_ok=True)
    (run / "pages" / f"{label}.json").write_text(json.dumps({"missing": missing, "errors": []}))


def test_run_without_comparisons_is_not_ok(tmp_path):
    assert not summarise(tmp_path)["ok"]
    shot(tmp_path, "gone", "a")
    assert summarise(tmp_path)["problems"] == ["no page was compared"]


def test_feature_missing_from_both_versions_fails(tmp_path):
    shot(tmp_path, "home", "a", "b")
    pages(tmp_path, "a", ["ledger", "old_page"])
    pages(tmp_path, "b", ["ledger"])
    s = summarise(tmp_path)
    assert not s["ok"]
    assert [r["feature"] for r in s["results"] if r["status"] == "missing"] == ["ledger"]


def test_feature_missing_from_one_version_still_passes(tmp_path):
    shot(tmp_path, "home", "a", "b")
    pages(tmp_path, "a", ["new_page"])
    pages(tmp_path, "b", [])
    assert summarise(tmp_path)["ok"]


def test_unknown_feature_name_is_rejected():
    with pytest.raises(SystemExit, match="ledgr"):
        cli.main(["run", "-c", "config/nirman-url.example.yaml", "--features", "home,ledgr"])


def test_branch_resolves_to_fetched_commit(tmp_path):
    def git(cwd, *args):
        cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "commit.gpgsign=false", *args]
        return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    up, cache = tmp_path / "up", tmp_path / "cache"
    up.mkdir()
    git(up, "init", "-b", "main")
    git(up, "commit", "--allow-empty", "-m", "1")
    git(up, "tag", "v1")
    first = git(up, "rev-parse", "HEAD")
    git(tmp_path, "clone", str(up), str(cache))
    git(up, "commit", "--allow-empty", "-m", "2")
    second = git(up, "rev-parse", "HEAD")
    git(cache, "fetch", "--all", "--tags")
    assert resolve_ref(cache, "main") == second
    assert resolve_ref(cache, "main~1") == resolve_ref(cache, "HEAD~1") == first
    assert resolve_ref(cache, "v1") == resolve_ref(cache, first[:8]) == first


@pytest.mark.parametrize("keep, stopped", [("1", ["stable"]), ("", ["stable", "new"])])
def test_keep_up_leaves_only_the_last_version(tmp_path, monkeypatch, keep, stopped):
    calls = []
    monkeypatch.setenv("REGRESS_KEEP_UP", keep)
    monkeypatch.setattr(git_target, "ensure_worktree", lambda *_: tmp_path)
    monkeypatch.setattr(git_target, "wait_ready", lambda *_: None)
    monkeypatch.setattr(git_target, "_run_script", lambda script, wt, cfg, t: calls.append((script, t.name)))
    targets = [Target(n, "git", base_url="http://x", extra={"sha": "0" * 40}) for n in ("stable", "new")]
    cfg = RunConfig("x", tmp_path, {"git": {"down": "down.sh"}}, "git", targets, {}, {}, [], tmp_path)
    for target in targets:
        with git_target.provisioned(cfg, tmp_path, target):
            pass
    assert [name for script, name in calls if script == "down.sh"] == stopped


def test_failing_up_script_gives_a_readable_error(tmp_path):
    (tmp_path / "up.sh").write_text("exit 3")
    target = Target("stable", "git", label="stable_abc")
    cfg = RunConfig("x", tmp_path, {}, "git", [target], {}, {}, [], tmp_path)
    with pytest.raises(SystemExit, match=r"up.sh failed for stable_abc \(exit 3\)"):
        git_target._run_script("up.sh", tmp_path, cfg, target)


def test_failing_down_script_does_not_hide_the_real_error(tmp_path, monkeypatch, capsys):
    (tmp_path / "up.sh").write_text("exit 0")
    (tmp_path / "down.sh").write_text("exit 1")
    monkeypatch.delenv("REGRESS_KEEP_UP", raising=False)
    monkeypatch.setattr(git_target, "ensure_worktree", lambda *_: tmp_path)
    monkeypatch.setattr(git_target, "wait_ready", lambda *_: None)
    target = Target("new", "git", base_url="http://x", label="new", extra={"sha": "0" * 40})
    cfg = RunConfig("x", tmp_path, {"git": {"down": "down.sh"}}, "git", [target], {}, {}, [], tmp_path)
    with pytest.raises(SystemExit, match="login failed"):
        with git_target.provisioned(cfg, tmp_path, target):
            raise SystemExit("login failed")
    assert "down.sh failed" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="down.sh failed"):
        with git_target.provisioned(cfg, tmp_path, target):
            pass

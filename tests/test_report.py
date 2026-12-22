"""report.html / summary.json, and `regress compare` on an existing run."""

import json

import pytest
from PIL import Image
from playwright.sync_api import sync_playwright

from regress import cli
from regress.compare.report import compare_run
from regress.config import DEFAULT_BUFFER

META = {"app": "x", "mode": "url", "buffer": DEFAULT_BUFFER}
CONFIG = "config/nirman-url.example.yaml"


def shot(run, feature, sizes):
    d = run / "screenshots" / feature
    d.mkdir(parents=True)
    for label, size in sizes.items():
        Image.new("RGB", size, "white").save(d / f"{label}.png")


def summarise(run):
    return compare_run(run, "a", "b", lambda f: DEFAULT_BUFFER, META, log=lambda *_: None)


def test_failed_capture_is_one_escaped_row(tmp_path):
    shot(tmp_path, "home", {"a": (50, 50)})
    (tmp_path / "pages").mkdir()
    for label, features in (("a", ["both"]), ("b", ["home", "both"])):
        errors = [{"feature": f, "error": "<script>alert(1)</script>"} for f in features]
        (tmp_path / "pages" / f"{label}.json").write_text(json.dumps({"missing": [], "errors": errors}))
    rows = {r["feature"]: r for r in summarise(tmp_path)["results"]}
    assert len(rows) == 2 and {r["status"] for r in rows.values()} == {"error"}
    assert rows["home"]["stable"] and rows["home"]["error"].startswith("new: ")
    assert "stable: " in rows["both"]["error"] and "new: " in rows["both"]["error"]
    page = (tmp_path / "report.html").read_text()
    assert "<script>alert" not in page and "&lt;script&gt;alert" in page


def test_slider_keeps_proportions_and_images_load(tmp_path):
    shot(tmp_path, "tall%20page", {"a": (800, 400), "b": (800, 800)})
    shot(tmp_path, "short", {"a": (800, 800), "b": (400, 400)})
    summarise(tmp_path)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto((tmp_path / "report.html").as_uri())
        for img in page.locator("img").all():
            img.scroll_into_view_if_needed()
        page.wait_for_function("[...document.images].every(i => i.complete)")
        page.wait_for_timeout(200)
        data = page.evaluate("""() => [...document.querySelectorAll('.slider')].map(s => ({
            height: s.offsetHeight,
            imgs: [...s.querySelectorAll('img')].map(i => [i.naturalWidth, i.naturalHeight, i.clientWidth, i.clientHeight])}))""")
        browser.close()
    assert len(data) == 2
    for slider in data:
        scales = []
        for nw, nh, cw, ch in slider["imgs"]:
            assert nw, "image did not load"
            assert ch / cw == pytest.approx(nh / nw, rel=0.02)
            scales.append(cw / nw)
            assert slider["height"] >= ch
        assert scales[0] == pytest.approx(scales[1], rel=0.02)


@pytest.fixture
def old_run(tmp_path, monkeypatch):
    for feature in ("home", "ledger", "auto_x"):
        shot(tmp_path / "run", feature, {"a": (50, 50), "b": (50, 50)})
    (tmp_path / "run" / "config.json").write_text(json.dumps(
        {"labels": ["a", "b"], "stable_url": "https://real-a.test", "new_url": "https://real-b.test"}))
    config = tmp_path / "c.yaml"
    config.write_text((cli.Path(__file__).parent.parent / CONFIG).read_text())
    monkeypatch.chdir(tmp_path)
    return tmp_path / "run"


def test_compare_opens_relative_run_and_keeps_captured_urls(old_run, monkeypatch):
    opened = []
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    assert cli.main(["compare", "-c", "c.yaml", "--run", "run", "--open"]) == 0
    assert opened == [(old_run / "report.html").as_uri()]
    assert json.loads((old_run / "summary.json").read_text())["stable_url"] == "https://real-a.test"


def test_compare_honours_features(old_run):
    assert cli.main(["compare", "-c", "c.yaml", "--run", "run", "--features", "home,auto_x"]) == 0
    results = json.loads((old_run / "summary.json").read_text())["results"]
    assert {r["feature"] for r in results} == {"home", "auto_x"}
    with pytest.raises(SystemExit, match="hoem"):
        cli.main(["compare", "-c", "c.yaml", "--run", "run", "--features", "home,hoem"])

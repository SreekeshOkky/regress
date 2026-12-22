"""Buffer behaviour of the pixel diff on synthetic pages."""

from pathlib import Path

from PIL import Image, ImageDraw

from regress.compare.diff import compare
from regress.seed import render

BASE = {"color_threshold": 0.1, "max_mismatch_pct": 0.5, "band_height": 120, "ignore_isolated": True}


def page(path: Path, pad_top: int = 0, extra_box: bool = False, width: int = 800) -> Path:
    """Header bar, then cards pushed down by `pad_top` (a generic padding change)."""
    img = Image.new("RGB", (width, 1000), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, width, 60], fill=(30, 40, 60))
    for i in range(6):
        y = 100 + pad_top + i * 140
        d.rectangle([40, y, width - 40, y + 110], outline=(200, 200, 210), fill=(245, 246, 250))
        d.text((60, y + 20), f"Card {i} - total 12,345", fill=(20, 20, 20))
    if extra_box:
        d.rectangle([300, 400, 500, 500], fill=(220, 40, 40))
    img.save(path)
    return path


def test_identical_pages_pass(tmp_path):
    a = page(tmp_path / "a.png")
    res = compare(a, a, {**BASE, "shift_px": 0})
    assert res.mismatched_px == 0 and res.passed


def test_padding_shift_needs_buffer(tmp_path):
    a = page(tmp_path / "a.png")
    b = page(tmp_path / "b.png", pad_top=6)
    strict = compare(a, b, {**BASE, "shift_px": 0})
    buffered = compare(a, b, {**BASE, "shift_px": 8}, tmp_path / "d.png")
    assert not strict.passed
    assert buffered.passed, buffered
    assert buffered.max_shift[1] == 6
    assert (tmp_path / "d.png").exists()


def test_real_change_still_caught_with_buffer(tmp_path):
    a = page(tmp_path / "a.png")
    b = page(tmp_path / "b.png", pad_top=6, extra_box=True)
    res = compare(a, b, {**BASE, "shift_px": 8})
    assert not res.passed
    assert res.mismatched_px >= 200 * 100 * 0.8


def test_seed_templates():
    ctx = {"site": {"id": "s1"}, "cats": [{"name": "Materials", "id": "c1"}], "item": {"amt": 5}}
    assert render("/sites/{{site.id}}/ledger", ctx) == "/sites/s1/ledger"
    assert render("{{cats[name=materials].id}}", ctx) == "c1"
    assert render({"amount": "{{item.amt}}"}, ctx) == {"amount": 5}


def test_nested_templates():
    ctx = {"cats": [{"name": "Labour", "id": "c2"}], "item": {"cat": "Labour"}}
    assert render("{{cats[name={{item.cat}}].id}}", ctx) == "c2"


def test_small_local_change_fails_on_any_page_length(tmp_path):
    """A missing button is under 0.5% of the page, but not of its band."""
    for height in (900, 5000):
        b = Image.new("RGB", (1440, height), "white")
        a = b.copy()
        ImageDraw.Draw(a).rectangle([100, 100, 239, 139], fill=(30, 90, 220))
        a.save(tmp_path / "a.png")
        b.save(tmp_path / "b.png")
        res = compare(tmp_path / "a.png", tmp_path / "b.png", {**BASE, "shift_px": 8})
        assert res.mismatch_pct < BASE["max_mismatch_pct"]
        assert not res.passed
        relaxed = {**BASE, "shift_px": 8, "max_band_mismatch_pct": 5}
        assert compare(tmp_path / "a.png", tmp_path / "b.png", relaxed).passed


def test_small_change_on_a_shifted_page_still_fails(tmp_path):
    """Ignoring realignment seams must not hide a real change next to them."""
    a = page(tmp_path / "a.png")
    b = page(tmp_path / "b.png", pad_top=6)
    img = Image.open(b)
    ImageDraw.Draw(img).rectangle([300, 420, 360, 450], fill=(220, 40, 40))
    img.save(b)
    res = compare(a, b, {**BASE, "shift_px": 8})
    assert res.mismatch_pct < BASE["max_mismatch_pct"] and not res.passed


def test_extra_height_is_shown_in_red(tmp_path):
    Image.new("RGB", (400, 400), "white").save(tmp_path / "a.png")
    Image.new("RGB", (400, 700), "white").save(tmp_path / "b.png")
    assert not compare(tmp_path / "a.png", tmp_path / "b.png", {**BASE, "shift_px": 8}, tmp_path / "d.png").passed
    diff = Image.open(tmp_path / "d.png")
    assert diff.size == (400, 700)
    r, g, b = diff.getpixel((200, 600))
    assert r > g + 50 and r > b + 50
    r, g, b = diff.getpixel((200, 200))
    assert r == g == b

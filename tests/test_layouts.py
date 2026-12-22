"""The band limit on many generated pages: harmless movement passes, local changes fail."""

import random

import pytest
from PIL import Image, ImageDraw, ImageFont

from regress.compare.diff import compare
from regress.config import DEFAULT_BUFFER

WORDS = "site ledger report total entry amount labour material cash note team budget paid due".split()
CHANGES = ("button", "bar", "paragraph", "footer")


def layout(seed: int, dy: int = 0, dx: int = 0, move_from: int = 0, change: str | None = None) -> Image.Image:
    """A page of cards, text and bars. Blocks from `move_from` on are moved by (dx, dy)."""
    rng = random.Random(seed)
    width = rng.choice((390, 800, 1440))
    height = 3600
    img = Image.new("RGB", (width, height + (40 if change == "footer" else 0)), "white")
    d = ImageDraw.Draw(img)
    y, n = 20, 0
    target = 8  # block that gets the change
    while y < height - 260:
        ox, oy = (dx, dy) if n >= move_from else (0, 0)
        x0, right = 20 + ox, width - 20 + ox
        top = y + oy
        kind = rng.choice(("card", "text", "heading", "bar"))
        words = [rng.choice(WORDS) for _ in range(120)]
        if change == "paragraph" and n == target:
            kind, words = "text", [w[::-1].upper() for w in words]
        elif n == target:
            kind = "text"
        size = {"card": 90, "text": 90, "heading": 50, "bar": 14}[kind]
        if kind == "card":
            d.rectangle([x0, top, right, top + size], fill=(245, 246, 250), outline=(200, 204, 214))
            d.text((x0 + 14, top + 14), " ".join(words[:3]), fill=(20, 20, 20), font=ImageFont.load_default(16))
        elif kind == "text":
            font, line, row = ImageFont.load_default(14), "", 0
            for w in words:
                if d.textlength(line + w, font=font) > width - 60:
                    d.text((x0, top + row * 18), line, fill=(40, 40, 50), font=font)
                    line, row = "", row + 1
                    if row == 5:
                        break
                line += w + " "
        elif kind == "heading":
            d.text((x0, top), " ".join(words[:2]), fill=(10, 10, 10), font=ImageFont.load_default(34))
        else:
            d.rectangle([x0, top, right, top + size], fill=(40, 90, 200))
        if n == target and change == "button":
            d.rectangle([x0, top + 20, x0 + 139, top + 59], fill=(30, 130, 80))
        if n == target and change == "bar":
            d.rectangle([x0, top + size + 4, right, top + size + 11], fill=(220, 40, 40))
        y += size + rng.choice((18, 24, 32))
        n += 1
    if change == "footer":
        d.rectangle([0, height, width, height + 39], fill=(30, 40, 60))
    return img


def run(tmp_path, a, b):
    a.save(tmp_path / "a.png")
    b.save(tmp_path / "b.png")
    # Only the band limit is under test here.
    return compare(tmp_path / "a.png", tmp_path / "b.png", {**DEFAULT_BUFFER, "max_mismatch_pct": 100})


@pytest.mark.parametrize("seed", range(24))
def test_harmless_movement_passes(tmp_path, seed):
    rng = random.Random(1000 + seed)
    dy, dx = [(rng.randint(-8, 8), 0), (0, rng.randint(-8, 8)), (8, 0)][seed % 3]
    res = run(tmp_path, layout(seed), layout(seed, dy, dx, move_from=rng.randint(0, 10)))
    assert res.passed, (dy, dx, res)


@pytest.mark.parametrize("dy", [0, 5, 8])
@pytest.mark.parametrize("change", CHANGES)
def test_local_change_fails_whether_or_not_the_page_moved(tmp_path, change, dy):
    for seed in (1, 2, 3):
        a, b = layout(seed), layout(seed, dy, change=change, move_from=2)
        assert not run(tmp_path, a, b).passed, (seed, "added")
        assert not run(tmp_path, b, a).passed, (seed, "removed")

"""Pixel comparison with a configurable buffer.

Buffer knobs (see config.DEFAULT_BUFFER):
  color_threshold   YIQ distance (0..1) for a pixel to count as different (pixelmatch-style).
  shift_px          content may move by up to this many px in x/y and still match.
  band_height       page is split into horizontal bands; each band finds its own best
                    offset, so a padding change that pushes *part* of the page down
                    is absorbed while real changes inside the band are still caught.
  ignore_isolated   drop lone mismatched pixels (anti-aliasing noise).
  max_mismatch_pct  pass/fail threshold on the mismatched share of pixels.
  max_band_mismatch_pct  the same threshold applied to each band, so a small local change
                    is not diluted by the rest of the page.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

# Max YIQ squared distance between black and white, as used by pixelmatch.
_MAX_YIQ = 35215.0


@dataclass
class DiffResult:
    mismatch_pct: float
    mismatched_px: int
    total_px: int
    passed: bool
    size_stable: tuple[int, int]
    size_new: tuple[int, int]
    shifted_bands: int
    max_shift: tuple[int, int]
    worst_band_pct: float = 0.0
    diff_file: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def _load(path: Path) -> np.ndarray:
    img = Image.open(path).convert("RGBA")
    bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
    return np.asarray(Image.alpha_composite(bg, img).convert("RGB"), dtype=np.float32)


def _yiq(rgb: np.ndarray) -> np.ndarray:
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    y = 0.29889531 * r + 0.58662247 * g + 0.11448223 * b
    i = 0.59597799 * r - 0.27417610 * g - 0.32180189 * b
    q = 0.21147017 * r - 0.52261711 * g + 0.31114694 * b
    return np.stack([y, i, q], axis=-1)


def _mismatch(a: np.ndarray, b: np.ndarray, thr2: float) -> np.ndarray:
    d = a - b
    delta = 0.5053 * d[..., 0] ** 2 + 0.299 * d[..., 1] ** 2 + 0.1957 * d[..., 2] ** 2
    return delta > thr2


def _region(img: np.ndarray, y0: int, y1: int, dy: int, dx: int, w: int) -> np.ndarray | None:
    """img[y0+dy:y1+dy, dx:dx+w] padded with NaN where it falls outside the image."""
    h_img, w_img = img.shape[:2]
    out = np.full((y1 - y0, w, 3), np.nan, dtype=np.float32)
    sy0, sy1 = max(y0 + dy, 0), min(y1 + dy, h_img)
    sx0, sx1 = max(dx, 0), min(dx + w, w_img)
    if sy0 >= sy1 or sx0 >= sx1:
        return out
    out[sy0 - (y0 + dy): sy1 - (y0 + dy), sx0 - dx: sx1 - dx] = img[sy0:sy1, sx0:sx1]
    return out


def _band_mask(a_band: np.ndarray, b: np.ndarray, y0: int, y1: int, dy: int, dx: int, thr2: float) -> np.ndarray:
    region = _region(b, y0, y1, dy, dx, a_band.shape[1])
    outside = np.isnan(region[..., 0])
    mask = _mismatch(a_band, np.nan_to_num(region), thr2)
    return mask | outside


def _worst_band_px(mask: np.ndarray, offsets: list[int], band_h: int) -> int:
    """Most mismatched pixels in any one band, ignoring realignment seams.

    A band that moved by dy leaves a strip up to |dy| px tall where it meets its neighbours.
    Around such bands, vertical runs that short are dropped; taller changes still count.
    """
    worst = 0
    for i, y0 in enumerate(range(0, mask.shape[0], band_h)):
        seam = max(abs(dy) for dy in offsets[max(i - 1, 0): i + 2])
        top = max(y0 - seam, 0)
        part = mask[top: y0 + band_h + seam]
        if seam and part.any():
            part = ndimage.binary_opening(part, np.ones((seam + 1, 1), bool))
        worst = max(worst, int(part[y0 - top: y0 - top + band_h].sum()))
    return worst


def _draw(a_rgb: np.ndarray, b_rgb: np.ndarray, mask: np.ndarray, shift: int) -> np.ndarray:
    """Stable page in grey with mismatches in red. Where `new` is larger, its extra area is
    appended, tinted red as far as it counts as changed (content stays readable)."""
    (h, w), (bh, bw) = mask.shape, b_rgb.shape[:2]
    gray = np.full((max(h, bh), max(w, bw)), 253.0, dtype=np.float32)
    gray[:bh, :bw] = b_rgb.mean(axis=2) * 0.25 + 190
    gray[:h, :w] = a_rgb.mean(axis=2) * 0.25 + 190
    canvas = np.repeat(gray[..., None], 3, axis=2)
    for extra in (canvas[h + shift:], canvas[:, w + shift:]):
        extra[...] = extra * 0.5 + np.array([230, 30, 60], dtype=np.float32) * 0.5
    canvas = canvas.clip(0, 255).astype(np.uint8)
    canvas[:h, :w][mask] = (230, 30, 60)
    return canvas


def compare(stable: Path, new: Path, buffer: dict, diff_out: Path | None = None) -> DiffResult:
    a_rgb, b_rgb = _load(stable), _load(new)
    a, b = _yiq(a_rgb), _yiq(b_rgb)
    thr2 = _MAX_YIQ * float(buffer.get("color_threshold", 0.1)) ** 2
    shift = int(buffer.get("shift_px", 0))
    band_h = int(buffer.get("band_height", 120))

    h, w = a.shape[:2]
    # Compare over stable's width; a different width on new shows up as mismatch columns.
    if b.shape[1] < w:
        b = np.pad(b, ((0, 0), (0, w - b.shape[1]), (0, 0)), constant_values=np.nan)
    mask = np.zeros((h, w), dtype=bool)
    shifted, max_dy, max_dx = 0, 0, 0
    offsets: list[int] = []

    for y0 in range(0, h, band_h):
        y1 = min(y0 + band_h, h)
        a_band = a[y0:y1]
        best = _band_mask(a_band, b, y0, y1, 0, 0, thr2)
        best_n, best_off = int(best.sum()), (0, 0)
        if best_n and shift:
            # Separable search: best vertical offset first, then horizontal around it.
            for dy in range(-shift, shift + 1):
                if dy == 0:
                    continue
                m = _band_mask(a_band, b, y0, y1, dy, 0, thr2)
                if (n := int(m.sum())) < best_n:
                    best, best_n, best_off = m, n, (dy, 0)
            dy0 = best_off[0]
            for dx in range(-shift, shift + 1):
                if dx == 0 or not best_n:
                    continue
                m = _band_mask(a_band, b, y0, y1, dy0, dx, thr2)
                if (n := int(m.sum())) < best_n:
                    best, best_n, best_off = m, n, (dy0, dx)
        if best_off != (0, 0):
            shifted += 1
            max_dy = max(max_dy, abs(best_off[0]))
            max_dx = max(max_dx, abs(best_off[1]))
        offsets.append(best_off[0])
        mask[y0:y1] = best

    if buffer.get("ignore_isolated", True):
        # Remove specks: keep a mismatched pixel only if a neighbour also mismatches.
        neighbours = ndimage.convolve(mask.astype(np.uint8), np.ones((3, 3), np.uint8), mode="constant") - mask
        mask &= neighbours > 0

    mismatched = int(mask.sum())
    # Extra height on `new` beyond what the shift buffer explains counts as changed.
    extra_rows = max(0, b.shape[0] - h - shift)
    extra_cols = max(0, b_rgb.shape[1] - w - shift)
    mismatched += extra_rows * w + extra_cols * h
    total = max(h, b.shape[0]) * w
    pct = 100.0 * mismatched / total if total else 0.0
    # Always relative to a full-height band, so a short last band is not extra sensitive.
    worst_band_pct = 100.0 * _worst_band_px(mask, offsets, band_h) / (band_h * w) if w else 0.0
    passed = (pct <= float(buffer.get("max_mismatch_pct", 0.5))
              and worst_band_pct <= float(buffer.get("max_band_mismatch_pct", 1.0)))

    diff_file = None
    if diff_out is not None:
        diff_out.parent.mkdir(parents=True, exist_ok=True)
        canvas = _draw(a_rgb, b_rgb, mask, shift)
        Image.fromarray(canvas).save(diff_out, optimize=True)
        diff_file = str(diff_out)

    return DiffResult(
        mismatch_pct=round(pct, 4),
        mismatched_px=mismatched,
        total_px=total,
        passed=passed,
        size_stable=(a.shape[1], a.shape[0]),
        size_new=(b_rgb.shape[1], b_rgb.shape[0]),
        shifted_bands=shifted,
        max_shift=(max_dx, max_dy),
        worst_band_pct=round(worst_band_pct, 4),
        diff_file=diff_file,
    )

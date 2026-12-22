"""Pair screenshots by feature, diff them and write report.html + summary.json."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from jinja2 import Environment

from .diff import compare

STATUS_ORDER = {"failed": 0, "error": 1, "missing": 2, "removed": 3, "added": 4, "passed": 5}


def compare_run(run_dir: Path, stable_label: str, new_label: str, buffer_for, meta: dict, log=print,
                only: list[str] | None = None, allow_removed: list[str] | None = None) -> dict:
    """`only` limits the comparison to these feature keys (all viewports). `allow_removed` lists
    the features that may answer 404 in the new version."""
    def wanted(feature: str) -> bool:
        return not only or feature.split("@")[0] in only

    errors: dict[str, list[str]] = {}  # feature -> capture errors, one entry per side
    missing = []
    gone: set[str] = set()  # 404/410 in the new version
    for label, side in ((stable_label, "stable"), (new_label, "new")):
        pj = run_dir / "pages" / f"{label}.json"
        if pj.exists():
            pages = json.loads(pj.read_text())
            if side == "new":
                gone = set(pages.get("not_found", [])) - set(allow_removed or [])
            missing.append({f for f in pages.get("missing", []) if wanted(f)})
            for err in pages.get("errors", []):
                if wanted(err["feature"]):
                    errors.setdefault(err["feature"], []).append(f"{side}: {err['error']}")

    shots = run_dir / "screenshots"
    rows = []
    for fdir in sorted(p for p in shots.iterdir() if p.is_dir()) if shots.exists() else []:
        feature = fdir.name
        if not wanted(feature):
            continue
        a, b = fdir / f"{stable_label}.png", fdir / f"{new_label}.png"
        row = {"feature": feature, "stable": None, "new": None, "diff": None}
        if a.exists():
            row["stable"] = str(a.relative_to(run_dir))
        if b.exists():
            row["new"] = str(b.relative_to(run_dir))
        if feature in errors:
            row.update(status="error", error="; ".join(errors.pop(feature)))
        elif a.exists() and b.exists():
            buf = buffer_for(feature.split("@")[0])
            try:
                res = compare(a, b, buf, run_dir / "diffs" / f"{feature}.png")
                row.update(res.as_dict())
                # Keep summary.json portable: only run-relative paths.
                row["diff"] = str(Path(row.pop("diff_file")).relative_to(run_dir))
                row["status"] = "passed" if res.passed else "failed"
                row["buffer"] = buf
            except Exception as exc:  # noqa: BLE001
                row.update(status="error", error=str(exc))
        elif a.exists() and feature.split("@")[0] in gone:
            row.update(status="error", error="new: page not found (HTTP 404/410), but it loads in stable. "
                                             "If it was removed on purpose, add it to allow_removed in the run config")
        elif a.exists():
            row["status"] = "removed"
        elif b.exists():
            row["status"] = "added"
        else:
            continue
        log(f"  {row['status']:<8} {feature:<30} {row.get('mismatch_pct', '')}")
        rows.append(row)

    # Pages that failed to capture and have no screenshot from either side.
    rows += [{"feature": f, "status": "error", "error": "; ".join(errs)} for f, errs in errors.items()]

    # Listed in pages.yaml but found in neither version: nothing was checked, so don't pass quietly.
    if len(missing) == 2:
        for feature in sorted(missing[0] & missing[1]):
            log(f"  missing  {feature}")
            rows.append({"feature": feature, "status": "missing",
                         "error": "no route of this feature loaded in either version (not logged in, or a stale pages.yaml?)"})

    rows.sort(key=lambda r: (STATUS_ORDER.get(r["status"], 9), -(r.get("mismatch_pct") or 0), r["feature"]))
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in STATUS_ORDER}
    problems = [f"{counts[s]} {s}" for s in ("failed", "error", "missing") if counts[s]]
    if not counts["passed"] + counts["failed"]:
        problems.append("no page was compared")
    summary = {
        **meta,
        "stable": stable_label,
        "new": new_label,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "counts": counts,
        "ok": not problems,
        "problems": problems,
        "results": rows,
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    (run_dir / "report.html").write_text(Environment(autoescape=True).from_string(TEMPLATE).render(s=summary))
    return summary


TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Visual regression: {{ s.stable }} vs {{ s.new }}</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--ink:#1d2330;--mute:#6b7385;--line:#e3e6ec;--fail:#c62f45;--pass:#1f8a4c;--warn:#b26a00;--info:#2d5fd3}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;background:var(--bg);color:var(--ink)}
header{padding:20px 28px;background:var(--card);border-bottom:1px solid var(--line);position:sticky;top:0;z-index:5}
h1{font-size:18px;margin:0 0 4px}.meta{color:var(--mute);font-size:12px}
.chips{display:flex;gap:8px;margin-top:12px;flex-wrap:wrap}
.chip{border:1px solid var(--line);background:var(--card);border-radius:999px;padding:4px 12px;cursor:pointer;font-size:13px}
.chip.on{background:var(--ink);color:#fff;border-color:var(--ink)}
main{padding:20px 28px;display:grid;gap:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}
.head{display:flex;align-items:center;gap:12px;padding:10px 14px;border-bottom:1px solid var(--line);cursor:pointer}
.head h2{font-size:15px;margin:0;flex:1}.badge{font-size:12px;font-weight:600;padding:2px 8px;border-radius:6px;color:#fff;text-transform:uppercase}
.failed .badge{background:var(--fail)}.passed .badge{background:var(--pass)}.error .badge,.missing .badge{background:var(--warn)}.added .badge,.removed .badge{background:var(--info)}
.num{font-variant-numeric:tabular-nums;color:var(--mute);font-size:12px}
.body{display:none;padding:14px}.card.open .body{display:block}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}.grid figure{margin:0}
figcaption{font-size:12px;color:var(--mute);margin-bottom:4px}
img{width:100%;border:1px solid var(--line);border-radius:6px;display:block}
.slider{position:relative;margin-top:14px;max-width:1100px}.slider .top{position:absolute;inset:0;overflow:hidden;width:50%}
.slider .top img{max-width:none;height:auto}
.slider input{width:100%;margin-top:6px}
.empty{padding:40px;text-align:center;color:var(--mute)}
code{background:#eef0f4;padding:1px 5px;border-radius:4px}
</style></head><body>
<header>
<h1>Visual regression: <code>{{ s.stable }}</code> → <code>{{ s.new }}</code></h1>
<div class="meta">{{ s.app }} · {{ s.mode }} mode · {{ s.generated_at }} · buffer: colour {{ s.buffer.color_threshold }}, shift ±{{ s.buffer.shift_px }}px, max mismatch {{ s.buffer.max_mismatch_pct }}% (per band {{ s.buffer.max_band_mismatch_pct }}%)
{% if s.problems %}<br><b>Not OK:</b> {{ s.problems|join(", ") }}{% endif %}
{% if s.stable_url %}<br>stable: {{ s.stable_url }} · new: {{ s.new_url }}{% endif %}</div>
<div class="chips">
<button class="chip on" data-f="all">All ({{ s.results|length }})</button>
{% for k,v in s.counts.items() %}{% if v %}<button class="chip" data-f="{{ k }}">{{ k|capitalize }} ({{ v }})</button>{% endif %}{% endfor %}
</div></header>
<main>
{% for r in s.results %}
<section class="card {{ r.status }}{% if r.status=='failed' %} open{% endif %}" data-s="{{ r.status }}">
<div class="head" onclick="this.parentNode.classList.toggle('open')">
<span class="badge">{{ r.status }}</span><h2>{{ r.feature }}</h2>
{% if r.mismatch_pct is defined %}<span class="num">{{ '%.3f'|format(r.mismatch_pct) }}% · {{ r.mismatched_px }} px{% if r.worst_band_pct is not none %} · worst band {{ '%.2f'|format(r.worst_band_pct) }}%{% endif %}{% if r.shifted_bands %} · {{ r.shifted_bands }} band(s) realigned, max shift {{ r.max_shift[0] }}×{{ r.max_shift[1] }}px{% endif %} · {{ r.size_stable[0] }}×{{ r.size_stable[1] }} → {{ r.size_new[0] }}×{{ r.size_new[1] }}</span>{% endif %}
</div>
<div class="body">
{% if r.error %}<p><b>Error:</b> {{ r.error }}</p>{% endif %}
<div class="grid">
<figure><figcaption>stable · {{ s.stable }}</figcaption>{% if r.stable %}<img loading="lazy" src="{{ r.stable|urlencode }}">{% else %}<div class="empty">not in this version</div>{% endif %}</figure>
<figure><figcaption>new · {{ s.new }}</figcaption>{% if r.new %}<img loading="lazy" src="{{ r.new|urlencode }}">{% else %}<div class="empty">not in this version</div>{% endif %}</figure>
<figure><figcaption>diff (red = changed after buffer)</figcaption>{% if r.diff %}<img loading="lazy" src="{{ r.diff|urlencode }}">{% else %}<div class="empty">–</div>{% endif %}</figure>
</div>
{% if r.stable and r.new %}
<div class="slider"><img loading="lazy" src="{{ r.new|urlencode }}"><div class="top"><img loading="lazy" src="{{ r.stable|urlencode }}"></div></div>
<input type="range" min="0" max="100" value="50" oninput="this.previousElementSibling.querySelector('.top').style.width=this.value+'%'">
<div class="num">drag: left = stable, right = new</div>
{% endif %}
</div></section>
{% else %}<div class="empty">No screenshots found.</div>{% endfor %}
</main>
<script>
document.querySelectorAll('.chip').forEach(c=>c.onclick=()=>{document.querySelectorAll('.chip').forEach(x=>x.classList.remove('on'));c.classList.add('on');
const f=c.dataset.f;document.querySelectorAll('.card').forEach(el=>el.style.display=(f==='all'||el.dataset.s===f)?'':'none')});
document.querySelectorAll('.slider').forEach(s=>{const top=s.querySelector('.top img');const base=s.querySelector(':scope>img');const fit=()=>{if(!base.naturalWidth||!top.naturalWidth)return;top.style.width=base.offsetWidth*top.naturalWidth/base.naturalWidth+'px';s.style.height=Math.max(base.offsetHeight,top.offsetHeight)+'px'};base.onload=top.onload=fit;new ResizeObserver(fit).observe(base);fit()});
</script>
</body></html>
"""

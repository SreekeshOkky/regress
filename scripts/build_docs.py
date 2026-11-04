"""Render docs/*.md to styled, self-contained HTML next to them (docs/<name>.html).

    .venv/bin/python scripts/build_docs.py

Links between docs (foo.md) are rewritten to foo.html; other relative links are kept.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

import markdown

DOCS = Path(__file__).resolve().parent.parent / "docs"

CSS = """
:root{--bg:#fbfbfc;--card:#fff;--ink:#1c2230;--mute:#5d6577;--line:#e4e7ee;--accent:#2d5fd3;--code:#f2f4f8;--pre:#141a26}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;font:16px/1.65 system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--ink);background:var(--bg)}
.layout{display:grid;grid-template-columns:260px minmax(0,1fr);max-width:1180px;margin:0 auto}
nav{position:sticky;top:0;height:100vh;overflow:auto;padding:32px 20px;border-right:1px solid var(--line);font-size:14px}
nav .brand{font-weight:700;margin-bottom:4px}nav .sub{color:var(--mute);font-size:12px;margin-bottom:20px}
nav a{display:block;color:var(--mute);text-decoration:none;padding:3px 0}nav a:hover{color:var(--accent)}
nav .l3{padding-left:14px;font-size:13px}nav .docs{margin-top:24px;padding-top:16px;border-top:1px solid var(--line)}
nav .docs a.on{color:var(--ink);font-weight:600}
main{padding:40px 56px 96px;min-width:0}
h1{font-size:30px;line-height:1.25;margin:0 0 12px}h2{font-size:22px;margin:48px 0 12px;padding-top:12px;border-top:1px solid var(--line)}
h3{font-size:17px;margin:32px 0 8px}a.anchor{color:var(--line);text-decoration:none;margin-left:6px;font-weight:400}
h1:hover a.anchor,h2:hover a.anchor,h3:hover a.anchor{color:var(--mute)}
p,li{max-width:76ch}a{color:var(--accent)}
code{font:13.5px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;background:var(--code);padding:1px 5px;border-radius:4px}
pre{position:relative;background:var(--pre);color:#e6e9f0;padding:16px 18px;border-radius:8px;overflow:auto;max-width:100%}
pre code{background:none;padding:0;color:inherit;font-size:13px}
pre button{position:absolute;top:8px;right:8px;font:12px system-ui;background:#2a3346;color:#cfd5e2;border:0;border-radius:5px;padding:3px 8px;cursor:pointer;opacity:.7}
pre button:hover{opacity:1}
table{border-collapse:collapse;margin:16px 0;font-size:14.5px;display:block;overflow:auto}
th,td{border:1px solid var(--line);padding:7px 12px;text-align:left;vertical-align:top}th{background:var(--code)}
blockquote{margin:16px 0;padding:8px 16px;border-left:3px solid var(--accent);background:#f3f6fd;color:var(--mute)}
hr{border:0;border-top:1px solid var(--line);margin:32px 0}
@media (max-width:860px){.layout{grid-template-columns:1fr}nav{position:static;height:auto;border-right:0;border-bottom:1px solid var(--line)}main{padding:24px 20px 64px}}
.diagram{margin:24px 0;padding:16px;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:auto}
.diagram svg{display:block;width:100%;height:auto;min-width:680px}
.diagram figcaption{color:var(--mute);font-size:13.5px;margin-top:10px}
.diagram .bx{fill:#fff;stroke:#c9d0dd;stroke-width:1.2}.diagram .bx.ac{fill:#eef3fe;stroke:#2d5fd3}
.diagram .bx.ok{fill:#ecf7f0;stroke:#1f8a4c}.diagram .bx.warn{fill:#fff6e8;stroke:#b26a00}
.diagram .grp{fill:#f7f8fb;stroke:#9aa3b5;stroke-dasharray:5 4}
.diagram .t{font:600 14px system-ui,-apple-system,sans-serif;fill:var(--ink)}.diagram .t.pass-no{fill:#c62f45}
.diagram .s{font:12.5px system-ui,-apple-system,sans-serif;fill:var(--mute)}
.diagram .m{font:12px ui-monospace,SFMono-Regular,Menlo,monospace;fill:#3d4558;white-space:pre}
.diagram .ln{stroke:#7a8396;stroke-width:1.5;fill:none}.diagram .hd{fill:#7a8396}
.diagram .cut{stroke:#9aa3b5;stroke-dasharray:4 3}.diagram .blk{fill:#d5dae4}.diagram .blk.chg{fill:#f3c5cc;stroke:#c62f45}
@media print{nav{display:none}.layout{display:block}pre{white-space:pre-wrap}pre button{display:none}}
"""

JS = """
document.querySelectorAll('pre').forEach(pre=>{const b=document.createElement('button');b.textContent='Copy';
b.onclick=()=>{navigator.clipboard.writeText(pre.innerText.replace(/Copy$/,'').trim());b.textContent='Copied';setTimeout(()=>b.textContent='Copy',1200)};pre.appendChild(b)});
"""


def render(md_path: Path, all_docs: list[Path]) -> str:
    text = md_path.read_text()
    conv = markdown.Markdown(extensions=["fenced_code", "tables", "toc", "sane_lists"],
                             extension_configs={"toc": {"permalink": "#", "permalink_class": "anchor"}})
    body = conv.convert(text)
    # docs/foo.md -> docs/foo.html (keep #fragments)
    body = re.sub(r'href="([^":#]+)\.md(#[^"]*)?"', lambda m: f'href="{m.group(1)}.html{m.group(2) or ""}"', body)
    title = next((t["name"] for t in conv.toc_tokens), md_path.stem)

    toc = []
    for h1 in conv.toc_tokens:
        for h2 in h1.get("children", []):
            toc.append(f'<a href="#{h2["id"]}">{h2["name"]}</a>')
            for h3 in h2.get("children", []):
                toc.append(f'<a class="l3" href="#{h3["id"]}">{h3["name"]}</a>')
    docs_nav = "".join(
        f'<a href="{d.stem}.html"{" class=on" if d == md_path else ""}>{html.escape(d.stem.replace("-", " ").capitalize())}</a>'
        for d in all_docs
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · regress</title><style>{CSS}</style></head>
<body><div class="layout">
<nav><div class="brand">regress</div><div class="sub">Visual regression across releases</div>
{''.join(toc)}<div class="docs">{docs_nav}</div></nav>
<main>{body}</main></div><script>{JS}</script></body></html>
"""


def main() -> None:
    docs = sorted(DOCS.glob("*.md"))
    for md in docs:
        out = md.with_suffix(".html")
        out.write_text(render(md, docs))
        print(f"wrote {out.relative_to(DOCS.parent)}")


if __name__ == "__main__":
    main()

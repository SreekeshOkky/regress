"""Replay a seed-data file through an app's HTTP API.

Seed file format (JSON or YAML) - see docs/sample-data-setup.md for the full guide:

    {
      "vars": {"month": "2026-10"},
      "steps": [
        {"id": "site", "method": "POST", "path": "/sites",
         "find": {"path": "/sites", "match": {"name": "Lakeview Villa"}},
         "body": {"name": "Lakeview Villa"}},
        {"id": "cats", "method": "GET", "path": "/sites/{{site.id}}/categories"},
        {"method": "POST", "path": "/sites/{{site.id}}/ledger",
         "items": [{"amt": 100, "cat": "Materials"}],
         "body": {"amount": "{{item.amt}}", "category_id": "{{cats[name=Materials].id}}"},
         "drop_on_422": ["paid_to"]}
      ]
    }

Templates: {{step_id.path.to.value}}, {{step_id[key=value].field}} for lists (templates may nest),
{{vars.x}}, {{item.x}} inside `items`, {{run_tag}}. A template that is the
whole string keeps the referenced value's type (number, object, ...).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx
import yaml

_TPL = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")  # innermost template only
_SEG = re.compile(r"([^.\[\]]+)|\[([^=\]]+)=([^\]]*)\]|\[(\d+)\]")


class SeedError(RuntimeError):
    pass


def _lookup(ctx: dict, expr: str) -> Any:
    cur: Any = ctx
    for name, key, val, idx in _SEG.findall(expr):
        if name:
            if isinstance(cur, dict) and name in cur:
                cur = cur[name]
            else:
                raise SeedError(f"Template '{expr}': no '{name}'")
        elif idx:
            cur = cur[int(idx)]
        else:
            matches = [x for x in (cur or []) if str(x.get(key, "")).lower() == val.lower()]
            if not matches:
                raise SeedError(f"Template '{expr}': nothing with {key}={val}")
            cur = matches[0]
    return cur


def render(value: Any, ctx: dict) -> Any:
    if isinstance(value, str):
        # Resolve innermost templates first so {{cats[name={{item.cat}}].id}} works.
        for _ in range(20):
            whole = _TPL.fullmatch(value.strip())
            if whole:
                return _lookup(ctx, whole.group(1))
            m = _TPL.search(value)
            if not m:
                return value
            value = value[: m.start()] + str(_lookup(ctx, m.group(1))) + value[m.end():]
        return value
    if isinstance(value, list):
        return [render(v, ctx) for v in value]
    if isinstance(value, dict):
        return {k: render(v, ctx) for k, v in value.items()}
    return value


def load_seed(path: Path) -> dict:
    text = path.read_text()
    return json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)


def _matches(row: dict, match: dict) -> bool:
    return all(str(row.get(k, "")).lower() == str(v).lower() for k, v in match.items())


def run_seed(seed_file: Path, api_base_url: str, token: str | None, run_tag: str = "", log=print) -> dict:
    """Execute all steps; returns the context (step results by id) for later use."""
    data = load_seed(seed_file)
    ctx: dict[str, Any] = {"vars": data.get("vars", {}), "run_tag": run_tag}
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    client = httpx.Client(base_url=api_base_url.rstrip("/"), headers=headers, timeout=30)

    for n, step in enumerate(data.get("steps", []), 1):
        sid = step.get("id")
        items = render(step.get("items"), ctx) if step.get("items") is not None else [None]
        results = []
        for item in items:
            local = {**ctx, "item": item} if item is not None else ctx
            path = render(step["path"], local)
            method = step.get("method", "POST").upper()

            # Idempotency: reuse an existing record instead of creating a duplicate.
            if step.get("find"):
                find = render(step["find"], local)
                resp = client.get(find.get("path", path), params=find.get("query"))
                if resp.status_code < 400:
                    rows = resp.json()
                    rows = rows if isinstance(rows, list) else rows.get(find.get("list_key", "items"), [])
                    hit = next((r for r in rows if _matches(r, find["match"])), None)
                    if hit is not None:
                        log(f"  [{n}] {sid or path}: exists, reusing")
                        results.append(hit)
                        continue

            body = render(step.get("body"), local) if step.get("body") is not None else None
            resp = client.request(method, path, json=body, params=render(step.get("query"), local))
            if resp.status_code == 422 and step.get("drop_on_422") and isinstance(body, dict):
                # Older versions may not know newer fields: retry without them.
                trimmed = {k: v for k, v in body.items() if k not in step["drop_on_422"]}
                resp = client.request(method, path, json=trimmed, params=render(step.get("query"), local))
            if resp.status_code >= 400 and resp.status_code not in step.get("allow_status", []):
                raise SeedError(f"Step {n} ({sid or path}) {method} {path} -> {resp.status_code}: {resp.text[:300]}")
            try:
                payload = resp.json() if resp.content else {}
            except ValueError:
                payload = {"raw": resp.text}
            results.append(payload)
        if step.get("items") is None:
            results = results[0]
        if sid:
            ctx[sid] = results
        count = f" x{len(items)}" if step.get("items") is not None else ""
        log(f"  [{n}] {step.get('method', 'POST').upper()} {step['path']}{count} ok")
    client.close()
    return ctx


def run_hooks(hooks: list[dict], api_base_url: str, token: str | None, ctx: dict, log=print) -> None:
    """Post-seed hooks, e.g. trigger aggregation jobs and wait for them.

    Each hook: {method, path, body?, wait_for?: {path, until: {field: value}, timeout_s, interval_s}}
    """
    import time

    headers = {"Authorization": f"Bearer {token}"} if token else {}
    with httpx.Client(base_url=api_base_url.rstrip("/"), headers=headers, timeout=60) as client:
        for hook in hooks or []:
            hook = render(hook, ctx)
            if hook.get("path"):
                resp = client.request(hook.get("method", "POST"), hook["path"], json=hook.get("body"))
                if resp.status_code >= 400:
                    raise SeedError(f"Hook {hook['path']} -> {resp.status_code}: {resp.text[:300]}")
                log(f"  hook {hook.get('method', 'POST')} {hook['path']} ok")
            wait = hook.get("wait_for")
            if wait:
                deadline = time.time() + wait.get("timeout_s", 300)
                while True:
                    data = client.get(wait["path"]).json()
                    if all(str(_lookup(data, k)) == str(v) for k, v in wait["until"].items()):
                        break
                    if time.time() > deadline:
                        raise SeedError(f"Hook wait on {wait['path']} timed out")
                    time.sleep(wait.get("interval_s", 5))
                log(f"  waited for {wait['path']}")

# regress

**Visual regression between two releases of a web app.** `regress` brings up both versions,
seeds the same data into each, screenshots every page the same way, and diffs the screenshots
with a buffer that ignores rendering noise and small layout shifts. You get an HTML report to
review and a `summary.json` plus exit code to gate a pipeline.

![Demo: the HTML report with stable, new and diff side by side, a slider sweeping between releases, and the diff close-up](docs/images/demo.gif)

## Why

Unit and API tests check behaviour, not looks. A CSS refactor, a dependency upgrade or a moved
route can break a page that every test still passes. `regress` makes the "click through every
page before release" check mechanical and repeatable:

- **Feature-keyed pages.** Screenshots are paired by feature, not URL, so a page whose route
  changed between releases is still compared.
- **Shift-tolerant diff.** Each horizontal band of the page finds its own best offset, so a
  padding change that pushes half the page down does not fail it, while real changes do.
- **Same data on both sides.** A seed file is replayed through each version's API, so the
  pages show identical records.
- **Deterministic capture.** Frozen clock, timezone and locale, animations off, masks for
  dynamic content. Comparing a build with itself passes every page.
- **Two modes.** Compare two deployed URLs (QA vs. prod), or build two git refs locally
  (branch vs. `main`).

## Quick start

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/playwright install chromium

# demo: Nirman, HEAD~5 vs main, built locally (Docker + Supabase CLI)
.venv/bin/python -m regress run -c config/nirman-git.yaml --open

# real: two deployed URLs (credentials from env vars)
.venv/bin/python -m regress run -c config/nirman-url.yaml --stable https://a.qa... --new https://b.qa...

# re-diff an existing run with a different buffer, without recapturing
.venv/bin/python -m regress compare -c config/nirman-git.yaml --run runs/<id> --shift-px 0
```

`pip install -e .` also works and adds a `regress` command.

## Documentation

| Guide | What it covers |
|---|---|
| [How it works](docs/how-it-works.md) ([HTML](docs/how-it-works.html)) | Purpose, run lifecycle, flow diagrams, page pairing, the diff algorithm, code map |
| [Getting started](docs/getting-started.md) ([HTML](docs/getting-started.html)) | Install, the two modes, buffer knobs, page pairing config, the report |
| [Adding a new repo](docs/adding-a-new-repo.md) ([HTML](docs/adding-a-new-repo.html)) | App profile, `up.sh` / `down.sh`, page map, run config |
| [Sample data setup](docs/sample-data-setup.md) ([HTML](docs/sample-data-setup.html)) | Writing the seed file (Nirman example) |

The HTML pages are built from the Markdown: `.venv/bin/python scripts/build_docs.py`.

## Layout

```
regress/            the framework (Python + Playwright)
apps/<app>/         everything app-specific: profile.yaml, pages.yaml, seed/, capture.py (optional)
config/*.yaml       run configs: which two versions, buffer, viewports
docs/               guides (Markdown + built HTML)
.claude/skills/     Claude Code skills (below)
tests/              diff, pass/fail and capture tests: pytest tests/
runs/<id>/          output (git-ignored): screenshots/, diffs/, report.html, summary.json
```

## Claude Code skills

- `/visual-regression` runs a regression and summarises the report.
- `/generate-playwright-script` explores an app with the Playwright MCP and writes
  `apps/<app>/{profile,pages}.yaml` and `capture.py`.

## License

[MIT](LICENSE)

---
name: visual-regression
description: Run a visual regression between two versions of a web app (deployed URLs, or git refs for demos) with this repo's regress framework, then summarise the HTML report. Use when the user asks to compare releases, check UI changes between versions or URLs, run the regression, or tune the pixel buffer.
---

# Visual regression run

The framework is in `regress/`, app definitions are in `apps/<app>/`, and run configs are in `config/`.
Read `docs/getting-started.md` if you need details.

## Inputs

Parse them from the user's request:
- `app`: a folder under `apps/` (default `nirman`).
- **URL mode (default, real use):** `stable=<url>`, `new=<url>`, and optionally the API base URLs.
  Credentials must be in env vars `STABLE_USER`/`STABLE_PASS`/`NEW_USER`/`NEW_PASS`.
  - If they are not set, ask the user to export them in their terminal.
  - Never write credentials to files and never echo them back.
- **Git mode (demo):** `--git stable=<ref> new=<ref>`. Uses `config/<app>-git.yaml`, which builds each ref locally.
- Buffer overrides: `shift_px`, `max_mismatch_pct`, `max_band_mismatch_pct`, `color_threshold`, `band_height`.
- Optionally a list of features to limit the run to.

## Steps

1. Check that the setup works:
   - `.venv/bin/python -c "import regress, playwright"` must succeed.
   - If not, run `.venv/bin/pip install -r requirements.txt && .venv/bin/playwright install chromium`.
2. Pick the config file:
   - URL mode: use `config/<app>-url.yaml`. If it is missing, copy `config/<app>-url.example.yaml` to it and fill in the URLs.
   - Git mode: use `config/<app>-git.yaml`.
3. Run it in the background, because git mode builds Docker images and can take 5–15 minutes:
   ```bash
   .venv/bin/python -u -m regress run -c config/<file>.yaml [--stable X --new Y] [--shift-px N] [--features a,b]
   ```
   Exit code 0 means every page passed. 1 means a failure, an error, a feature missing from both versions, or nothing compared. It is also 1 when the run could not finish (bad config, `up.sh` failed); then there is no new `summary.json`.
4. Read `runs/<latest>/summary.json`, not the HTML. Report:
   - The counts (passed, failed, error, missing, added, removed) and `problems`, which says why a run is not ok.
   - Each failed page with its `mismatch_pct` and `max_shift`.
   - The features that were added or removed.
   - The path to `runs/<id>/report.html`.
5. Look at the diff PNGs of the failed pages (`runs/<id>/diffs/<feature>.png`) with the Read tool and describe what changed: layout shift, colour, new element, data difference.
6. If a failure is only a uniform shift or spacing change that the user considers acceptable, suggest a buffer change and re-diff without recapturing:
   ```bash
   .venv/bin/python -m regress compare -c config/<file>.yaml --run runs/<id> --shift-px 12
   ```
   If a failure is caused by dynamic content (timestamps, random IDs, live data), suggest adding a `masks:` / `hide:` selector in `apps/<app>/pages.yaml`.

## Notes

- Screenshots are stored as `runs/<id>/screenshots/<feature>/<target>_<sha|host>.png`.
- When `pages.yaml` misses pages, or a new app has to be added, use the `generate-playwright-script` skill.
- In git mode, Nirman's local stack uses ports 8080 and 55320–55329. `REGRESS_KEEP_UP=1` leaves the last version running.

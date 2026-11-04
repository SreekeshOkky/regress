---
name: generate-playwright-script
description: Explore a running web app with the Playwright MCP (log in, walk every page, tab and modal) and generate the regression capture files for it - apps/<app>/profile.yaml, pages.yaml and capture.py - then verify them with a dry capture. Use when adding a new app to the visual regression setup, when pages are missing from screenshots, or when the user asks to generate or update the Playwright script for an app.
---

# Generate the Playwright capture script for an app

Goal: running `python -m regress run` against this app screenshots **every page a user can reach**, reliably, with the same feature keys in every version.

## Inputs (ask only if missing)

- `app`: a short folder name (`apps/<app>/`).
- `base_url` of a running instance: local dev, QA, or a git-mode build left up with `REGRESS_KEEP_UP=1`.
- Credentials:
  - Read them from env vars such as `APP_USER`/`APP_PASS`, or from the app's own seed or example-config files for a local build.
  - Never write real credentials into files or repeat them in chat. A local test user goes in `profile.yaml` under `git.credentials` only.
- Optionally the repo URL (enables git mode) and the API base URL (enables seeding).

## Tools

Use the **Playwright MCP** (`mcp__playwright__browser_*`):
- `browser_navigate`, `browser_snapshot` (accessibility tree: prefer it over screenshots for structure), `browser_click`, `browser_type`, `browser_take_screenshot`, `browser_network_requests`.

Fallbacks, in order, if it is not connected:
1. The built-in browser tools.
2. `python -m regress discover -c <url-config> --mode url --stable <base_url>`, which prints what the crawler and the current `pages.yaml` resolve to.

If the app's source is available, also read its router (for example `src/App.jsx`, `app/` or `pages/` folders, `urls.py`). The router is the authoritative list of routes and of which routes take params.

## Procedure

1. **Login.**
   - Navigate to `base_url` and snapshot the page.
   - Identify stable selectors for the user field, the password field and the submit button. Prefer `name`, `type`, `aria-label`, `data-testid` and role/text, in that order. Avoid generated class names.
   - Log in, then record what proves success: an element that appears, or the password field detaching.
   - Find how the API token can be read for seeding: localStorage key, cookie, or the `Authorization` header in `browser_network_requests`. Write it as `auth.token_js`.
2. **Map the navigation.**
   - From the logged-in shell, list every nav link, menu item, tab and button that changes the route. Visit each one and record its URL pattern.
   - Replace IDs with params (`/projects/123` becomes `/projects/:projectId`) and note which seeded entity provides each param.
   - Include role-specific pages (admin/builder) and pages behind feature flags.
3. **Find in-page states worth their own screenshot**, such as tabs, modals, drawers, an expanded accordion, or an empty versus a filled state. Each one becomes its own feature with `actions:`.
4. **Find unstable regions**: clocks, relative times ("3 min ago"), avatars, random IDs, charts with animation, carousels, toasts, the cookie banner. Each goes into `masks:` (painted magenta) or `hide:`. Also choose a `capture.freeze_time` that matches the seed data's dates.
5. **Write the files** in `apps/<app>/`, following the Nirman versions in `apps/nirman/` as reference:
   - `profile.yaml`: `login.steps`, `auth.token_js`, `capture.*`, `masks`, `hide`, `seed`, `post_seed_hooks`, and `git.*` if there is a repo.
   - `pages.yaml`: `params`, then `features` (one key per page or state). Each feature has `routes` (candidate routes in order, newest layout first), plus optional `actions`, `masks` and `hide`. Then `crawl` settings.
     - Keep feature keys **stable across versions**: name them by what the page *is* (`invoices`, `invoice_detail`), not by its URL.
   - `capture.py`: only for what YAML cannot express. Start from [capture_template.py](capture_template.py), keep the functions you need and delete the rest:
     - `login(page, username, password, base_url)` for SSO, multi-step or iframe logins.
     - `discover(page, base_url) -> list[str]` for routes the crawler cannot see (button-driven navigation).
     - `prepare(page, feature)` for per-feature waits, for example a chart finishing rendering.
6. **Verify.**
   - Write `config/<app>-url.yaml` (copy `config/nirman-url.example.yaml`) pointing **both** targets at the same `base_url`.
   - Run `.venv/bin/python -m regress run -c config/<app>-url.yaml --no-seed`.
   - Expected result: every feature `passed` with about 0% mismatch, and no `error` rows. Any non-zero mismatch on the same build is flakiness: add a mask, a wait, or a `prepare` step, then run again.
   - Open a few `runs/<id>/screenshots/*/*.png` with Read to check that they show real content, not spinners or the login page.
7. **Report** the features captured, the masks added, and anything you could not reach (and why). If the app has an API but no seed file yet, point the user to `docs/sample-data-setup.md`.

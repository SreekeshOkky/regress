# Running the regression for a new git repo

To compare versions of a new app, add one folder that describes the app (`apps/<app>/`) and
one run config (`config/<app>-git.yaml`). The framework code in `regress/` does not change.

The example below uses an app called `myapp`. Nirman's setup in [apps/nirman/](../apps/nirman/)
is a complete working reference.

## 1. Create `apps/myapp/`

```
apps/myapp/
  profile.yaml      # repo, start/stop scripts, login, credentials
  up.sh / down.sh   # how to build and run one version locally
  pages.yaml        # which pages to screenshot
  seed/data.json    # sample data (optional)
  capture.py        # custom Playwright hooks (optional)
```

### `profile.yaml`

Copy [apps/nirman/profile.yaml](../apps/nirman/profile.yaml) and change these parts:

```yaml
name: myapp
repo: https://github.com/<owner>/<repo>.git

git:
  up: up.sh
  down: down.sh
  base_url: http://localhost:3000          # where the app is served once up.sh finishes
  api_base_url: http://localhost:3000/api  # only needed for seeding
  ready_url: http://localhost:3000/health  # polled until it answers
  ready_timeout_s: 600
  env: {}                                  # extra env vars passed to up.sh / down.sh
  credentials:                             # local test user that up.sh creates or seeds
    username: regress@myapp.test
    password: Regress-Test-2026

login:
  url: /login
  steps:
    - fill: "input[name=email]"
      value: "{{username}}"
    - fill: "input[name=password]"
      value: "{{password}}"
    - click: "button[type=submit]"
    - wait_for: "nav"

auth:
  # JS that returns the API token after login (only needed for seeding)
  token_js: "localStorage.getItem('token')"

seed: seed/data.json
post_seed_hooks: []          # aggregation jobs to trigger and wait for (see sample-data-setup.md)

capture:
  freeze_time: "2026-10-31T10:00:00Z"   # match the dates in your seed data
  client_nav: true                      # single-page apps: navigate in-app, not by full reloads
pages: pages.yaml
masks: []                    # selectors painted over in every screenshot (clocks, avatars)
hide: []                     # selectors hidden in every screenshot
```

Step types available in `login.steps` and in a page's `actions`: `goto`, `fill` + `value`,
`click`, `press`, `hover`, `wait_for` (+ `state`), `wait_ms`, `eval`.

### `up.sh` / `down.sh`

These run with the current directory set to a checkout of the ref being tested. The framework
sets these environment variables for them:

| Variable | Value |
|---|---|
| `WORKTREE` | Path of the checkout (`.work/<app>/<short-sha>/`) |
| `REGRESS_USER` / `REGRESS_PASS` | `git.credentials` from the profile |
| Everything in `git.env` | Your own settings |

`up.sh` must build the app, start it at `git.base_url`, and create the test user. For
example, for a docker-compose app:

```bash
#!/usr/bin/env bash
set -euo pipefail
cd "$WORKTREE"
cp .env.example .env
docker compose up --build -d
# run migrations / create the test user, e.g.:
docker compose exec -T api python manage.py create_user "$REGRESS_USER" "$REGRESS_PASS"
```

`down.sh` stops it again:

```bash
#!/usr/bin/env bash
cd "$WORKTREE" && docker compose down -v
```

`down.sh` should leave a clean state, because the next version starts right after it on the
same ports.

### `pages.yaml`

One key per page (a "feature"). Screenshots are paired across versions by this key, so a page
whose URL changed between versions is still compared. List every route a feature has had;
for each version, the first route that loads without redirecting or an HTTP error is used.

```yaml
params:
  projectId: "{{project_main.id}}"   # from a seed step; otherwise picked up by the crawler
features:
  dashboard: { routes: ["/"] }
  projects:  { routes: ["/projects"] }
  project:   { routes: ["/projects/:projectId", "/p/:projectId"] }
  settings:  { routes: ["/settings"] }
  project_edit:                      # a UI state as its own screenshot
    routes: ["/projects/:projectId"]
    actions:
      - click: "text=Edit"
      - wait_for: "[role=dialog]"
    masks: [".last-updated"]
crawl: { enabled: true, start: ["/"], max_pages: 40, exclude: ["/logout*"] }
include_unmapped: true               # pages the crawler finds that aren't listed -> auto_<path>
```

### `seed/data.json` (optional)

[sample-data-setup.md](sample-data-setup.md) explains the format. Without a seed file, run with
`--no-seed`, and the screenshots show whatever data the test user already has.

### `capture.py` (optional)

Only needed for what the YAML cannot express: SSO or multi-step logins, routes that are only
reachable through buttons, or waiting for slow widgets. Start from
[capture_template.py](../.claude/skills/generate-playwright-script/capture_template.py).

## 2. Create `config/myapp-git.yaml`

```yaml
app: myapp
mode: git
targets:
  stable: { ref: HEAD~5 }   # any branch, tag, sha or HEAD~N (HEAD = remote default branch)
  new:    { ref: main }
buffer:
  color_threshold: 0.1
  max_mismatch_pct: 0.5
  shift_px: 8
viewports:
  - { name: desktop, width: 1440, height: 900 }
overrides: {}               # per-feature buffer, e.g. {dashboard: {max_mismatch_pct: 2, max_band_mismatch_pct: 4}}
output_dir: runs
```

## 3. Run it

```bash
.venv/bin/python -m regress run -c config/myapp-git.yaml --open
```

To compare different refs without editing the config:

```bash
.venv/bin/python -m regress run -c config/myapp-git.yaml --stable v1.4.0 --new feature/new-ui
```

The framework:

1. Clones the repo once into `.cache/`.
2. For each version in turn (stable first, then new):
   1. Checks out the ref into `.work/myapp/<sha>/`.
   2. Runs `up.sh`.
   3. Logs in.
   4. Seeds the sample data.
   5. Takes the screenshots.
   6. Runs `down.sh`.
3. Compares the screenshots and writes `runs/<id>/report.html` and `summary.json`.

The command exits with 1 if any page fails or nothing was compared, so it can gate CI.

## Tips

- **Let Claude write the page map.** Start the app once, then run `/generate-playwright-script`
  with its URL. It explores the app with the Playwright MCP and writes `profile.yaml`,
  `pages.yaml` and, when needed, `capture.py`. You still write `up.sh` and `down.sh` yourself.
- **Check that screenshots are repeatable first.** Compare a ref with itself:
  ```bash
  REGRESS_KEEP_UP=1 .venv/bin/python -m regress run -c config/myapp-git.yaml --stable main --new main
  ```
  Every page should pass at 0%. A page that doesn't has dynamic content (clocks, random IDs,
  live data): add a `masks:` or `hide:` selector, or a `wait_for` action.
  `REGRESS_KEEP_UP=1` leaves the app running afterwards so you can look at it.
- **See what gets captured.** With the app running, print what the crawler and `pages.yaml`
  resolve to:
  ```bash
  .venv/bin/python -m regress discover -c config/myapp-git.yaml --mode url --stable http://localhost:3000
  ```
- **Ports.** Both versions use the same ports, one after the other. If they clash with something
  already running on your machine, change the ports in `up.sh`. Nirman's
  [up.sh](../apps/nirman/up.sh) moves Supabase to 55320–55329 this way.
- **Tune the buffer without recapturing:**
  ```bash
  .venv/bin/python -m regress compare -c config/myapp-git.yaml --run runs/<id> --shift-px 12
  ```
- **Deployed URLs (the real case).** You only need `profile.yaml`, `pages.yaml` and the seed file.
  Skip `up.sh`, `down.sh` and the `git:` block. Use `mode: url` with the two base URLs, and keep
  credentials in environment variables. See [nirman-url.example.yaml](../config/nirman-url.example.yaml).

# Setting up sample data (Nirman example)

Visual regression only works when both versions show **the same data**. This guide shows how
to define that data once, as a seed file, and have the framework load it into each version
through the app's own API before screenshots are taken.

Nirman ([SreekeshOkky/Nirman](https://github.com/SreekeshOkky/Nirman)) is the worked example.
Its files are in [apps/nirman/](../apps/nirman/).

---

## 1. Where seeding sits in a run

```
for each version (stable, then new):
  provision      git mode: build the ref locally  |  url mode: nothing (already deployed)
  login (UI)     Playwright signs in with the target's credentials
  token          profile.auth.token_js reads the API token from the logged-in page
  seed           replay apps/<app>/seed/data.json against api_base_url
  hooks          post_seed_hooks: trigger aggregation jobs and wait until they finish
  capture        crawl + screenshot every feature
compare + report
```

Seeding runs **after** login because most apps hand out the API token at login. Reading the
token from the browser means the framework needs no separate auth code per app.

## 2. Pick the data

Aim for data that makes every page show something meaningful:

| Goal | Nirman choice |
|---|---|
| Every list and table has rows | 2 sites, 20 ledger entries, 3 notes |
| Charts and totals have more than one bucket | Entries spread over Aug, Sep and Oct 2026, across 9 categories, income and expense |
| Pagination or empty states, if you want them covered | Site 2 has only 4 entries (short list) |
| Custom data, not just defaults | One user category, "Interior Works" |
| **Nothing depends on "now"** | Fixed dates. The browser clock is frozen at `2026-10-31` (`capture.freeze_time`) |

Fixed dates and a frozen clock matter. Without them, "This month", "3 days ago" or a chart
window shift between the two runs, and every page shows up as a diff.

## 3. Find the API calls

For each entity, find the create endpoint, its required fields, and a list endpoint (used for
idempotency). For Nirman (from `api/routes.py` and `api/schemas.py`):

| Entity | Create | List (for `find`) | Notes |
|---|---|---|---|
| User category | `POST /api/categories` `{name, type}` | – | Returns 409 if the name exists, so allow it |
| Site | `POST /api/sites` `{name, location, client_name, budget, start_date, ...}` | `GET /api/sites`, a plain list | Builder only. Default categories are created by a DB trigger |
| Site categories | – | `GET /api/sites/{id}/categories` | Needed to turn a category **name** into its id |
| Ledger entry | `POST /api/sites/{id}/ledger` `{entry_type, category_id, amount, entry_date, paid_to, description, payment_method}` | `GET /api/sites/{id}/ledger?page_size=100` returns `{items: [...]}` | `paid_to` exists only in newer versions |
| Note | `POST /api/sites/{id}/notes` `{content}` | `GET /api/sites/{id}/notes` | Feature flag `notes` |

Tip: the quickest way to find these is to click through the app once with the browser DevTools
network tab open (or the Playwright MCP's `browser_network_requests`) and copy the requests
the UI makes.

## 4. Write the seed file

`apps/<app>/seed/data.json` (YAML works too) is a list of **steps** run in order. Each step's
response is saved under its `id`, so later steps can use it.

```jsonc
{
  "vars": {},                       // your own constants, used as {{vars.name}}
  "steps": [
    {
      "id": "cat_custom",
      "method": "POST", "path": "/categories",
      "body": {"name": "Interior Works", "type": "expense"},
      "allow_status": [409]          // already exists: fine
    },
    {
      "id": "site_main",
      "method": "POST", "path": "/sites",
      "find": {"path": "/sites", "match": {"name": "Lakeview Villa"}},   // reuse if present
      "body": {"name": "Lakeview Villa", "location": "Whitefield, Bengaluru",
               "client_name": "Mehta family", "budget": 4500000,
               "start_date": "2026-08-01", "expected_end_date": "2027-06-30"}
    },
    {
      "id": "cats_main",
      "method": "GET", "path": "/sites/{{site_main.id}}/categories"
    },
    {
      "id": "ledger_main",
      "method": "POST", "path": "/sites/{{site_main.id}}/ledger",
      "items": [
        {"type": "income",  "cat": "Client payment", "amount": 500000, "date": "2026-08-02",
         "paid_to": "Mehta family", "desc": "First milestone payment", "method": "bank_transfer"},
        {"type": "expense", "cat": "Materials", "amount": 84250, "date": "2026-08-05",
         "paid_to": "Sri Balaji Cements", "desc": "Cement 200 bags", "method": "upi"}
      ],
      "find": {"path": "/sites/{{site_main.id}}/ledger", "query": {"page_size": 100},
               "match": {"description": "{{item.desc}}"}},
      "body": {
        "entry_type": "{{item.type}}",
        "category_id": "{{cats_main[name={{item.cat}}].id}}",
        "amount": "{{item.amount}}",
        "entry_date": "{{item.date}}",
        "paid_to": "{{item.paid_to}}",
        "description": "{{item.desc}}",
        "payment_method": "{{item.method}}"
      },
      "drop_on_422": ["paid_to"]
    }
  ]
}
```

### Step fields

| Field | Meaning |
|---|---|
| `id` | Name for the step's response. With `items`, it holds a list of responses |
| `method`, `path` | HTTP call, relative to the target's `api_base_url` |
| `body`, `query` | JSON body and query string, after template rendering |
| `items` | Repeat the step once per item. Inside the step, `{{item.x}}` is the current item |
| `find` | Before creating, `GET find.path` and reuse the first row that matches every field in `find.match`. This is what makes re-running safe on a shared QA deployment. A paginated `{items: [...]}` response is understood; set `list_key` for other wrappers |
| `allow_status` | Status codes that are not errors (for example 409 Conflict) |
| `drop_on_422` | Fields to remove and retry without, if the version rejects the body with 422. This keeps one seed file working for older and newer versions |

### Templates

* `{{site_main.id}}` gives a field of an earlier step's response.
* `{{cats_main[name=Materials].id}}` picks from a list response by a field (case-insensitive).
* Templates can nest: `{{cats_main[name={{item.cat}}].id}}`.
* `{{vars.x}}` reads from `vars`, and `{{run_tag}}` reads from `profile.run_tag`.
* If a template is the **whole** value, the original type is kept (numbers stay numbers).

Do not confuse these with `${env:NAME}` in the YAML configs. That form reads environment
variables and is used for credentials.

## 5. Aggregations and background jobs

Many apps compute reports asynchronously, so data must be "ready" before the screenshots.
Declare that in `profile.yaml`:

```yaml
post_seed_hooks:
  - method: POST
    path: /admin/aggregations/run          # trigger
    body: {scope: "all"}
    wait_for:                               # poll until done
      path: /admin/aggregations/status
      until: {state: "done"}
      timeout_s: 600
      interval_s: 10
```

Nirman computes totals when a page is requested, so its `post_seed_hooks` is empty.

## 6. Users and credentials

* **Git mode (local builds):** the profile's `git.credentials` are test values. Nirman's `up.sh`
  passes them to `scripts/seed_builder.py`, which creates the account with the `builder` role,
  so a fresh clone needs no manual sign-up.
* **URL mode (deployed QA):** the account must already exist. Credentials come from environment
  variables referenced in the config (`${env:STABLE_USER}`), never from files.

## 7. Seeding a shared, already-deployed QA environment

* Give every create step a `find` so a second run reuses the records instead of duplicating
  them. Duplicates would change list lengths and break the comparison.
* Use the **same seed file** for stable and new so both get identical data.
* If a QA environment has extra data you do not control, mask or hide those regions in
  `pages.yaml` (`masks:` / `hide:`), or point the comparison at a dedicated test tenant or account.
* Set `seed: false` on a target whose data is loaded some other way (for example a DB snapshot).

## 8. Check it by hand

```bash
# local Nirman: bring one version up and leave it running
REGRESS_KEEP_UP=1 .venv/bin/python -m regress run -c config/nirman-git.yaml --stable main --new main --features home
# then open http://localhost:8080 and sign in with the git.credentials in apps/nirman/profile.yaml
```

The seed context of every run is saved to `runs/<id>/seed/<label>.json`, so you can see
exactly what was created or reused.

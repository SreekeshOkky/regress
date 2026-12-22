# How regress works

`regress` answers one question before a release: **what visibly changed between version A and
version B of this web app?** It brings up both versions, gives them the same data, screenshots
every page the same way, and diffs the screenshots with a buffer that ignores noise and small
layout shifts. The result is an HTML report a person can review in minutes and a
`summary.json` plus exit code that a pipeline can gate on.

This page explains what happens inside a run. For commands and configuration, see the
existing guides: [Getting started](getting-started.md),
[Adding a new repo](adding-a-new-repo.md) and [Sample data setup](sample-data-setup.md).

## What it is for

Unit and API tests check behaviour, not looks. A CSS refactor, a dependency upgrade or a moved
route can break a page that every test still passes. Manual click-through before each release
is slow and misses things. `regress` makes that check mechanical:

- **Release sign-off.** Compare the current production build with the release candidate in QA.
- **Refactors.** A change that should not alter the UI should produce zero failed pages.
- **Reviewing a branch.** Build `main` and a feature branch locally and see every page that moved.
- **Upgrades.** Framework, design-system or browser-support changes, checked page by page.

It is not a unit-test replacement and does not inspect the DOM. It compares pixels, after
removing the sources of noise that make naive screenshot diffs useless.

## The big picture

<figure class="diagram">
<svg viewBox="0 0 900 250" role="img" aria-label="Pipeline: inputs, provision, seed and capture, compare, outputs">
<defs><marker id="a1" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="hd"/></marker></defs>
<rect class="grp" x="188" y="22" width="364" height="190" rx="12"/>
<text class="s" x="370" y="234" text-anchor="middle">runs for stable, then again for new (one version at a time)</text>
<rect class="bx" x="10" y="40" width="160" height="150" rx="8"/>
<text class="t" x="24" y="68">Inputs</text>
<text class="m" x="24" y="92">config/&lt;run&gt;.yaml</text>
<text class="m" x="24" y="112">apps/&lt;app&gt;/</text>
<text class="s" x="24" y="134">profile · pages · seed</text>
<text class="s" x="24" y="152">capture.py (optional)</text>
<rect class="bx ac" x="200" y="40" width="150" height="150" rx="8"/>
<text class="t" x="214" y="68">1 · Provision</text>
<text class="s" x="214" y="92">git: worktree + up.sh</text>
<text class="s" x="214" y="112">url: already deployed</text>
<text class="s" x="214" y="132">wait until ready</text>
<rect class="bx ac" x="380" y="40" width="160" height="150" rx="8"/>
<text class="t" x="394" y="68">2 · Seed &amp; capture</text>
<text class="s" x="394" y="92">log in (Playwright)</text>
<text class="s" x="394" y="112">seed via the API</text>
<text class="s" x="394" y="132">crawl + feature map</text>
<text class="s" x="394" y="152">full-page screenshots</text>
<rect class="bx ac" x="570" y="40" width="150" height="150" rx="8"/>
<text class="t" x="584" y="68">3 · Compare</text>
<text class="s" x="584" y="92">pair by feature</text>
<text class="s" x="584" y="112">buffered pixel diff</text>
<text class="s" x="584" y="132">pass / fail per page</text>
<rect class="bx ok" x="750" y="40" width="140" height="150" rx="8"/>
<text class="t" x="764" y="68">Outputs</text>
<text class="m" x="764" y="92">report.html</text>
<text class="m" x="764" y="112">summary.json</text>
<text class="s" x="764" y="134">exit code 0 / 1</text>
<path class="ln" d="M170,115 H198" marker-end="url(#a1)"/>
<path class="ln" d="M350,115 H378" marker-end="url(#a1)"/>
<path class="ln" d="M540,115 H568" marker-end="url(#a1)"/>
<path class="ln" d="M720,115 H748" marker-end="url(#a1)"/>
</svg>
<figcaption>Everything app-specific lives in <code>apps/&lt;app&gt;/</code>; the framework in <code>regress/</code> is the same for every app.</figcaption>
</figure>

Two kinds of input drive a run:

- A **run config** (`config/*.yaml`) says *which two versions* to compare (git refs or URLs),
  the buffer, the viewports and per-page overrides.
- An **app profile** (`apps/<app>/`) says *how to use the app*: how to bring it up, log in,
  read the API token, seed data, which pages exist, and what to mask.

Splitting them means one app profile serves many comparisons (QA vs. prod, branch vs. `main`),
and a new app needs only a new profile, not new framework code.

## What happens in a run

<figure class="diagram">
<svg viewBox="0 0 900 1010" role="img" aria-label="Run lifecycle flowchart">
<defs><marker id="a2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="hd"/></marker></defs>
<rect class="grp" x="180" y="190" width="715" height="626" rx="12"/>
<text class="s" x="194" y="210">for target in [stable, new]</text>
<text class="s" x="198" y="511" text-anchor="middle" transform="rotate(-90 198 511)">then the new version</text>
<rect class="bx" x="250" y="20" width="400" height="66" rx="8"/>
<text class="t" x="266" y="42">Load config</text>
<text class="s" x="266" y="60">run config + app profile, ${env:VAR}, CLI flags</text>
<text class="m" x="266" y="77">regress/config.py</text>
<rect class="bx" x="250" y="106" width="400" height="66" rx="8"/>
<text class="t" x="266" y="128">Prepare targets</text>
<text class="s" x="266" y="146">git: clone, resolve refs · url: label by host</text>
<text class="m" x="266" y="163">provision/git_target.py · url_target.py</text>
<rect class="bx ac" x="250" y="220" width="400" height="66" rx="8"/>
<text class="t" x="266" y="242">Bring the version up</text>
<text class="s" x="266" y="260">git: worktree → up.sh → wait for ready_url · url: ping</text>
<text class="m" x="266" y="277">provisioned() enter</text>
<rect class="bx ac" x="250" y="306" width="400" height="66" rx="8"/>
<text class="t" x="266" y="328">Open a frozen browser</text>
<text class="s" x="266" y="346">fixed clock, timezone, locale · animations off</text>
<text class="m" x="266" y="363">capture/browser.py · Session</text>
<rect class="bx ac" x="250" y="392" width="400" height="66" rx="8"/>
<text class="t" x="266" y="414">Log in</text>
<text class="s" x="266" y="432">profile login.steps, or login() in capture.py</text>
<text class="m" x="266" y="449">Session.login()</text>
<polygon class="bx warn" points="450,478 560,511 450,544 340,511"/>
<text class="t" x="450" y="516" text-anchor="middle">seed: true?</text>
<rect class="bx ac" x="660" y="478" width="230" height="66" rx="8"/>
<text class="t" x="676" y="500">Seed via the API</text>
<text class="s" x="676" y="518">token_js → steps → hooks</text>
<text class="m" x="676" y="535">regress/seed.py</text>
<rect class="bx ac" x="250" y="564" width="400" height="66" rx="8"/>
<text class="t" x="266" y="586">Discover pages</text>
<text class="s" x="266" y="604">BFS crawl + pages.yaml routes → feature list</text>
<text class="m" x="266" y="621">capture/crawler.py · manifest.py</text>
<rect class="bx ac" x="250" y="650" width="400" height="66" rx="8"/>
<text class="t" x="266" y="672">Screenshot each feature × viewport</text>
<text class="s" x="266" y="690">full page, masks and hide applied</text>
<text class="m" x="266" y="707">screenshots/&lt;feature&gt;/&lt;label&gt;.png</text>
<rect class="bx ac" x="250" y="736" width="400" height="66" rx="8"/>
<text class="t" x="266" y="758">Tear down</text>
<text class="s" x="266" y="776">down.sh (REGRESS_KEEP_UP=1 keeps the last one)</text>
<text class="m" x="266" y="793">provisioned() exit</text>
<rect class="bx" x="250" y="840" width="400" height="66" rx="8"/>
<text class="t" x="266" y="862">Compare and report</text>
<text class="s" x="266" y="880">pair by feature · buffered diff · report + summary</text>
<text class="m" x="266" y="897">compare/report.py · diff.py</text>
<rect class="bx ok" x="250" y="926" width="400" height="66" rx="8"/>
<text class="t" x="266" y="948">Exit</text>
<text class="s" x="266" y="966">0 if nothing failed or errored, else 1</text>
<text class="m" x="266" y="983">CI can gate on this</text>
<path class="ln" d="M450,86 V104" marker-end="url(#a2)"/>
<path class="ln" d="M450,172 V218" marker-end="url(#a2)"/>
<path class="ln" d="M450,286 V304" marker-end="url(#a2)"/>
<path class="ln" d="M450,372 V390" marker-end="url(#a2)"/>
<path class="ln" d="M450,458 V476" marker-end="url(#a2)"/>
<path class="ln" d="M560,511 H658" marker-end="url(#a2)"/>
<text class="s" x="598" y="503">yes</text>
<path class="ln" d="M450,544 V562" marker-end="url(#a2)"/>
<text class="s" x="460" y="558">no</text>
<path class="ln" d="M775,544 V597 H652" marker-end="url(#a2)"/>
<path class="ln" d="M450,630 V648" marker-end="url(#a2)"/>
<path class="ln" d="M450,716 V734" marker-end="url(#a2)"/>
<path class="ln" d="M250,769 H215 V253 H248" marker-end="url(#a2)"/>
<path class="ln" d="M450,802 V838" marker-end="url(#a2)"/>
<path class="ln" d="M450,906 V924" marker-end="url(#a2)"/>
</svg>
<figcaption><code>python -m regress run</code>, from config to exit code. The blue steps run once per version.</figcaption>
</figure>

Notes on the steps that are not obvious from the diagram:

- **Labels.** Each version gets a label that names its screenshots: `stable_<sha7>` in git mode,
  `stable_<host>` (or your `label:`) in URL mode. If both URL targets resolve to the same label,
  `_a` / `_b` is appended so files never collide.
- **One version at a time.** In git mode the stable build is brought up, captured and torn down
  before the new build starts. Both run on the same ports and origin, so cookies, CORS and
  absolute URLs behave identically and the screenshots are comparable.
- **Seeding happens after login,** because the API token usually only exists in the logged-in
  page. The token is read with the profile's `auth.token_js`, the seed is replayed, aggregation
  hooks run, and the page is reloaded so the UI shows the new data.
- **Errors don't stop the run.** A page that throws while capturing is recorded in
  `pages/<label>.json` and shows up as an *error* row in the report; the other pages continue.
- **`compare` re-diffs without recapturing.** `regress compare --run runs/<id>` re-runs only the
  last step with new buffer flags, so tuning the buffer takes seconds.
- **`discover`** logs in to a running app and prints what the crawler and `pages.yaml` resolve
  to, without screenshotting anything. Use it when writing a new `pages.yaml`.

## Where the versions come from

**URL mode** (real use) points at two deployed environments. Nothing is built; the provisioner
only labels the targets and checks that each URL is reachable. Credentials come from
environment variables (`${env:STABLE_PASS}`), never from the config file.

**Git mode** (demo and branch review) builds two refs of the app's repository locally:

<figure class="diagram">
<svg viewBox="0 0 900 280" role="img" aria-label="Git mode provisioning">
<defs><marker id="a3" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="hd"/></marker></defs>
<rect class="bx" x="20" y="20" width="190" height="80" rx="8"/>
<text class="t" x="34" y="48">Clone once</text>
<text class="m" x="34" y="70">.cache/repos/&lt;app&gt;</text>
<text class="s" x="34" y="88">later runs: git fetch</text>
<rect class="bx" x="240" y="20" width="190" height="80" rx="8"/>
<text class="t" x="254" y="48">Resolve ref</text>
<text class="s" x="254" y="70">branch, tag, sha, HEAD~N</text>
<text class="s" x="254" y="88">HEAD = remote default</text>
<rect class="bx" x="460" y="20" width="190" height="80" rx="8"/>
<text class="t" x="474" y="48">Add worktree</text>
<text class="m" x="474" y="70">.work/&lt;app&gt;/&lt;sha7&gt;</text>
<text class="s" x="474" y="88">detached, reused</text>
<rect class="bx ac" x="680" y="20" width="190" height="80" rx="8"/>
<text class="t" x="694" y="48">Run up.sh</text>
<text class="s" x="694" y="70">cwd = worktree</text>
<text class="m" x="694" y="88">REGRESS_USER / _PASS</text>
<rect class="bx ac" x="680" y="180" width="190" height="80" rx="8"/>
<text class="t" x="694" y="208">Wait until ready</text>
<text class="s" x="694" y="230">poll ready_url until</text>
<text class="s" x="694" y="248">status &lt; 500</text>
<rect class="bx ok" x="460" y="180" width="190" height="80" rx="8"/>
<text class="t" x="474" y="208">Seed &amp; capture</text>
<text class="s" x="474" y="230">same steps as URL mode</text>
<rect class="bx ac" x="240" y="180" width="190" height="80" rx="8"/>
<text class="t" x="254" y="208">Run down.sh</text>
<text class="s" x="254" y="230">last ref stays up with</text>
<text class="m" x="254" y="248">REGRESS_KEEP_UP=1</text>
<rect class="bx" x="20" y="180" width="190" height="80" rx="8"/>
<text class="t" x="34" y="208">Next ref</text>
<text class="s" x="34" y="230">same ports, same origin</text>
<path class="ln" d="M210,60 H238" marker-end="url(#a3)"/>
<path class="ln" d="M430,60 H458" marker-end="url(#a3)"/>
<path class="ln" d="M650,60 H678" marker-end="url(#a3)"/>
<path class="ln" d="M775,100 V178" marker-end="url(#a3)"/>
<path class="ln" d="M680,220 H652" marker-end="url(#a3)"/>
<path class="ln" d="M460,220 H432" marker-end="url(#a3)"/>
<path class="ln" d="M240,220 H212" marker-end="url(#a3)"/>
</svg>
<figcaption>Worktrees are keyed by commit, so re-running the same comparison reuses them. <code>up.sh</code> may patch the worktree (ports, flags) but never commits.</figcaption>
</figure>

The framework knows nothing about Docker, Supabase or any stack: `up.sh` and `down.sh` in the
app profile do the app-specific work. How to write them is in
[Adding a new repo](adding-a-new-repo.md#upsh-downsh).

## Same data on both sides

Two versions with different data would differ on every page. So the same seed file
(`apps/<app>/seed/data.json`) is replayed into each version **through its public HTTP API**,
not the database. That keeps seeding independent of the schema, which is exactly what changes
between releases. Steps can find existing records first, so re-seeding a shared QA environment
is idempotent, and later steps can reference ids returned by earlier ones (`{{site_main.id}}`).
Those ids also fill route parameters in `pages.yaml`.

The seed format, templates and aggregation hooks are covered in
[Sample data setup](sample-data-setup.md); they are not repeated here.

## Making screenshots repeatable

A visual diff is only useful if the same build always produces the same pixels. The browser
session removes every source of run-to-run noise it can. Comparing a build with itself
(`config/nirman-local-url.yaml`) is the check: all pages should pass.

| Source of noise | What regress does | Where |
|---|---|---|
| "Today", relative dates, "this month" | `capture.freeze_time` fixes `Date.now()`; timers keep running so the app still works | `browser.py` |
| Timezone, locale, number formats | Context created with `capture.timezone`, `capture.locale` | `browser.py` |
| Animations, transitions, caret blink | Injected CSS sets durations to 0, hides the caret; `reduced_motion=reduce` | `browser.py` |
| Scrollbars | Hidden with `::-webkit-scrollbar` | `browser.py` |
| HiDPI differences | `device_scale_factor=1` | `browser.py` |
| Cached app shells | Service workers blocked | `browser.py` |
| Late data, web fonts | Wait for network idle, `document.fonts.ready`, then `settle_ms` | `Session.settle()` |
| Avatars, tokens, live timestamps | `masks` paint selectors magenta; `hide` makes them invisible | `screenshot()` |
| SPA redirect races on cold load | `client_nav` opens routes with the History API inside the loaded app | `Session.open()` |
| Anti-aliasing specks | Removed in the diff (`ignore_isolated`) | `diff.py` |

## Finding and pairing pages

Screenshots are paired by **feature key** (`ledger`, `reports`, ...), not by URL, because
routes move between releases. Nirman's ledger moved from `/ledger` to `/sites/:siteId`; keyed
by URL, that would be one *removed* and one *added* page instead of one comparison.

<figure class="diagram">
<svg viewBox="0 0 900 310" role="img" aria-label="Page discovery: pages.yaml and crawler feed manifest.build">
<defs><marker id="a4" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="hd"/></marker></defs>
<rect class="bx" x="20" y="20" width="250" height="120" rx="8"/>
<text class="t" x="34" y="46">pages.yaml features</text>
<text class="m" x="34" y="70">ledger:</text>
<text class="m" x="34" y="88">  - /sites/:siteId</text>
<text class="m" x="34" y="106">  - /ledger</text>
<text class="s" x="34" y="126">candidate routes, in order</text>
<rect class="bx" x="20" y="170" width="250" height="120" rx="8"/>
<text class="t" x="34" y="196">Crawler (breadth-first)</text>
<text class="s" x="34" y="220">same-origin a[href] links</text>
<text class="m" x="34" y="240">/sites/3f2a… → /sites/:id</text>
<text class="s" x="34" y="262">one visit per page template</text>
<text class="s" x="34" y="280">up to max_pages</text>
<rect class="bx ac" x="330" y="60" width="240" height="190" rx="8"/>
<text class="t" x="344" y="86">manifest.build()</text>
<text class="s" x="344" y="112">fill :params from seed,</text>
<text class="s" x="344" y="130">else from a crawled URL</text>
<text class="s" x="344" y="156">open each route in order;</text>
<text class="s" x="344" y="174">keep the first that does</text>
<text class="s" x="344" y="192">not redirect elsewhere</text>
<text class="s" x="344" y="218">unknown crawled pages</text>
<text class="m" x="344" y="236">→ auto_&lt;path&gt;</text>
<rect class="bx ok" x="630" y="60" width="250" height="190" rx="8"/>
<text class="t" x="644" y="86">Feature list (per version)</text>
<text class="m" x="644" y="112">home      → /</text>
<text class="m" x="644" y="132">ledger    → /sites/9c1…</text>
<text class="m" x="644" y="152">reports   → /sites/9c1…/summary</text>
<text class="m" x="644" y="172">auto_help → /help</text>
<text class="s" x="644" y="200">no route works:</text>
<text class="s" x="644" y="218">feature is "missing" here</text>
<path class="ln" d="M270,80 C300,80 300,120 328,120" marker-end="url(#a4)"/>
<path class="ln" d="M270,230 C300,230 300,190 328,190" marker-end="url(#a4)"/>
<path class="ln" d="M570,155 H628" marker-end="url(#a4)"/>
</svg>
<figcaption>Each version builds its own feature list. A capture.py <code>discover()</code> hook can add crawl start points the links don't reach.</figcaption>
</figure>

After both versions are captured, `compare/report.py` walks `screenshots/<feature>/` and looks
for one file per label:

| Stable screenshot | New screenshot | Status | Fails the run? |
|---|---|---|---|
| yes | yes | `passed` or `failed`, from the diff | only if `failed` |
| yes | no | `removed` | no |
| yes | no, answers 404/410 | `error`, unless in `allow_removed` | yes |
| no | yes | `added` | no |
| capture threw, or HTTP error | | `error` | yes |
| in neither version, but listed in `pages.yaml` | | `missing` | yes |

A run in which no page was compared also fails.

With more than one viewport, feature keys become `<feature>@<viewport>` and per-feature buffer
overrides still apply. The configuration side (routes, params, `client_nav`) is in
[Getting started](getting-started.md#how-pages-are-found-and-paired).

## How the diff works

A plain pixel diff fails a whole page when a margin grows by 4 px, because everything below it
moves. `regress` instead splits the page into horizontal **bands** and lets each band find its
own best alignment within `shift_px`. Movement is absorbed; content that actually changed is
still counted.

<figure class="diagram">
<svg viewBox="0 0 900 320" role="img" aria-label="Band alignment example">
<text class="t" x="150" y="28" text-anchor="middle">stable</text>
<text class="t" x="440" y="28" text-anchor="middle">new</text>
<rect class="bx" x="40" y="40" width="220" height="240" rx="4"/>
<rect class="bx" x="330" y="40" width="220" height="240" rx="4"/>
<path class="cut" d="M40,100 H260 M40,160 H260 M40,220 H260 M330,100 H550 M330,160 H550 M330,220 H550"/>
<rect class="blk" x="55" y="58" width="190" height="16" rx="3"/>
<rect class="blk" x="55" y="112" width="160" height="10" rx="2"/>
<rect class="blk" x="55" y="132" width="120" height="10" rx="2"/>
<rect class="blk" x="55" y="174" width="120" height="32" rx="4"/>
<rect class="blk" x="55" y="240" width="150" height="12" rx="2"/>
<rect class="blk" x="345" y="58" width="190" height="16" rx="3"/>
<rect class="blk" x="345" y="118" width="160" height="10" rx="2"/>
<rect class="blk" x="345" y="138" width="120" height="10" rx="2"/>
<rect class="blk chg" x="345" y="174" width="180" height="32" rx="4"/>
<rect class="blk" x="345" y="240" width="150" height="12" rx="2"/>
<text class="m" x="270" y="74">1</text><text class="m" x="270" y="134">2</text><text class="m" x="270" y="194">3</text><text class="m" x="270" y="254">4</text>
<text class="t" x="590" y="70">✓ band 1 · offset (0, 0)</text>
<text class="s" x="590" y="88">identical</text>
<text class="t" x="590" y="130">✓ band 2 · offset (0, +6)</text>
<text class="s" x="590" y="148">padding shift absorbed by shift_px</text>
<text class="t pass-no" x="590" y="190">✗ band 3 · no offset helps</text>
<text class="s" x="590" y="208">changed pixels are counted</text>
<text class="t" x="590" y="250">✓ band 4 · offset (0, 0)</text>
<text class="s" x="590" y="268">identical</text>
<text class="s" x="40" y="306">Bands are band_height tall (default 120 px); the drawing uses 4 for clarity.</text>
</svg>
<figcaption>Band 2 moved down 6 px and still matches. Band 3's card got wider; no offset makes that go away, so those pixels count.</figcaption>
</figure>

What `compare()` in [`regress/compare/diff.py`](../regress/compare/diff.py) does, step by step:

1. **Load** both PNGs, flatten transparency onto white and convert to the YIQ colour space.
   The per-pixel distance is the perceptual YIQ metric that pixelmatch uses, so
   `color_threshold` behaves like pixelmatch's `threshold`.
2. **For each band** of the stable image, compare it with the new image at offset (0, 0). If it
   is not already a perfect match, search vertical offsets `-shift_px..+shift_px`, then
   horizontal offsets around the best vertical one (a separable search: `2·(2·shift+1)` tries,
   not `(2·shift+1)²`). The offset with the fewest mismatched pixels wins. Pixels that fall
   outside the new image count as mismatched.
3. **Drop specks.** A mismatched pixel with no mismatched neighbour (3×3) is removed.
4. **Count size changes.** Rows that the new page has beyond the stable height plus `shift_px`
   are counted as fully changed, so a page that grew is not silently passed.
5. **Decide.** `mismatch % = mismatched px / (max height × width)`. The page passes when it is
   at most `max_mismatch_pct` and no single band is above `max_band_mismatch_pct`. That second
   check slides over the page and works both ways (gone from stable, new in new). A pixel only
   counts if no 9×9 patch around it is found intact within `shift_px` in the other version, so
   moved content is ignored (per-feature overrides apply).
6. **Draw** `diffs/<feature>.png`: the stable page washed out to grey with the remaining
   mismatched pixels in red. If the new page is larger, its extra area is added and tinted red.

The meaning and defaults of each knob are in [Getting started](getting-started.md#the-buffer).
The tests in `tests/test_diff.py` pin the behaviour: identical images pass, a small padding
shift passes, real content changes fail. `tests/test_layouts.py` checks the band
limit on generated pages; `tests/test_gate.py` and `tests/test_capture.py` pin when
a run may report success.

## What a run leaves behind

```
runs/<YYYYmmdd-HHMMSS>/
  config.json                    what was compared: app, mode, refs/URLs, buffer, labels
  seed/<label>.json              ids returned while seeding each version
  pages/<label>.json             feature → URL each version used, missing features, capture errors
  screenshots/<feature>/<label>.png
  diffs/<feature>.png            red = changed after the buffer
  summary.json                   per-page status, mismatch %, offsets, counts, ok
  report.html                    failed first; side by side + slider overlay; filter chips
```

`config.json` is what lets `regress compare` re-diff an old run. `pages/` and `seed/` are the
first place to look when a page is unexpectedly *missing* or shows the wrong record.

## Code map

| Module | Responsibility |
|---|---|
| `regress/cli.py` | `run`, `compare`, `discover` subcommands; orchestrates the run; exit code |
| `regress/config.py` | Loads run config + app profile, `${env:VAR}` expansion, buffer defaults and overrides |
| `regress/provision/git_target.py` | Clone cache, ref resolution, worktrees, `up.sh` / `down.sh`, readiness polling |
| `regress/provision/url_target.py` | Labels deployed targets, reachability check |
| `regress/capture/browser.py` | Deterministic Playwright session, login, token, step language, screenshot |
| `regress/capture/crawler.py` | Breadth-first crawl, URL → template folding (`:id`) |
| `regress/capture/manifest.py` | Resolves `pages.yaml` features to concrete URLs per version |
| `regress/capture/shoot.py` | Captures one version end to end: login → seed → discover → screenshots |
| `regress/seed.py` | Replays the seed file through the API; templates; post-seed hooks |
| `regress/compare/diff.py` | Banded, shift-tolerant pixel diff |
| `regress/compare/report.py` | Pairs screenshots, statuses, `summary.json`, `report.html` |

## Extension points

Most apps need only YAML. When they need more, these are the hooks, all inside
`apps/<app>/` so the framework stays generic:

- **Step language** (`login.steps`, per-feature `actions`): `goto`, `fill`, `click`, `press`,
  `wait_for`, `wait_ms`, `hover`, `eval`. Use `actions` to open a tab or modal before the shot.
- **`capture.py`** (optional Python, loaded at runtime):
  `login(page, username, password, base_url)` for SSO or multi-step logins,
  `discover(page, base_url)` to return extra crawl start paths,
  `prepare(page, feature)` to adjust a page right before its screenshot.
- **`post_seed_hooks`** to trigger aggregation or background jobs after seeding.
- **`masks` / `hide`** globally in the profile or per feature.

`/generate-playwright-script` writes these files by exploring the app; the manual route is in
[Adding a new repo](adding-a-new-repo.md).

## Design decisions and limits

- **Pixels, not DOM.** A DOM diff misses CSS regressions and flags harmless markup changes. A
  pixel diff shows what users see; the buffer handles the noise.
- **Feature keys, not URLs,** so moved routes are still compared (see above).
- **Seed through the API, not the database,** so seeding survives schema changes.
- **Versions run one after another,** so both see the same origin and ports. The cost is that a
  git-mode run takes two build cycles.
- **Chromium only,** one browser at a time. Cross-browser differences are out of scope.
- **Truly dynamic content** (live feeds, random ads, third-party widgets) must be masked,
  hidden or frozen; the buffer will not absorb it.
- **Full-page screenshots** of very long pages are large; use `--features` to limit a run while
  iterating.

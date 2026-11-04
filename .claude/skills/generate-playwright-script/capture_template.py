"""apps/<app>/capture.py - optional per-app Playwright hooks for the regress framework.

regress/capture/browser.py loads this module if it exists. Every function is optional:
delete the ones the app does not need (YAML in profile.yaml / pages.yaml covers most apps).

It can also run on its own for a quick check:
    .venv/bin/python apps/<app>/capture.py https://qa.example.com   (APP_USER / APP_PASS in env)
"""

from __future__ import annotations

import os
import sys

from playwright.sync_api import Page


def login(page: Page, username: str, password: str, base_url: str) -> None:
    """Replaces profile.yaml `login.steps` - use for SSO redirects, multi-step or iframe logins."""
    page.goto(base_url)
    page.get_by_label("Email").fill(username)
    page.get_by_role("button", name="Continue").click()
    page.get_by_label("Password").fill(password)
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_url(lambda url: "/login" not in url)


def discover(page: Page, base_url: str) -> list[str]:
    """Extra start paths for the crawler (routes reached via buttons/JS, not <a href>)."""
    paths: list[str] = []
    for item in page.get_by_role("navigation").get_by_role("button").all():
        item.click()
        page.wait_for_load_state("networkidle")
        paths.append(page.url.replace(base_url, "") or "/")
    return paths


def prepare(page: Page, feature: str) -> None:
    """Runs before each screenshot - wait for slow widgets, close banners, open states."""
    if feature == "dashboard":
        page.wait_for_selector("canvas, svg.chart", state="visible")
    banner = page.locator("[data-testid=cookie-banner] button")
    if banner.count():
        banner.first.click()


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright

    url = sys.argv[1]
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        pg = browser.new_page(viewport={"width": 1440, "height": 900})
        login(pg, os.environ["APP_USER"], os.environ["APP_PASS"], url)
        for p in ["/", *discover(pg, url)]:
            pg.goto(url.rstrip("/") + p)
            prepare(pg, p.strip("/") or "home")
            print("ok", p)
        browser.close()

import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from Paths import LOGS

from Sessions import load_session, save_session
from Sites import get_site

LAST_RUN = {}


class NeedsHuman(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def wait_for_rate_limit(site):
    last = LAST_RUN.get(site["name"])
    if last is None:
        return
    remaining = site["min_delay_seconds"] - (time.monotonic() - last)
    if remaining > 0:
        time.sleep(remaining)


def screenshot_path(site_name):
    LOGS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return LOGS / f"Scraper-Error-{site_name}-{stamp}.png"


def run_task(site_name, fn, headless=True):
    site = get_site(site_name)
    wait_for_rate_limit(site)
    storage_state = load_session(site_name)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless)
        context = browser.new_context(storage_state=storage_state)
        page = context.new_page()
        page.set_default_timeout(site["timeout_seconds"] * 1000)
        try:
            result = fn(page, site)
            save_session(site_name, context.storage_state())
            return result
        except NeedsHuman:
            page.screenshot(path=str(screenshot_path(site_name)))
            raise
        except Exception:
            page.screenshot(path=str(screenshot_path(site_name)))
            raise
        finally:
            LAST_RUN[site["name"]] = time.monotonic()
            context.close()
            browser.close()

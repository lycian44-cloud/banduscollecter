from __future__ import annotations

import json
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

from src.config import load_config


def probe_selectors() -> None:
    load_dotenv()
    config = load_config()

    report = {
        "post_selectors": {},
        "title_selectors": {},
        "content_selectors": {},
        "author_selectors": {},
        "datetime_selectors": {},
        "comment_selectors": {},
    }

    with sync_playwright() as p:
        browser_launcher = getattr(p, config.browser, p.chromium)
        browser = browser_launcher.launch(headless=config.browser_headless)
        context = browser.new_context()
        page = context.new_page()

        page.goto(f"{config.base_url}/band/{config.band_id}/post", wait_until="domcontentloaded")
        page.wait_for_timeout(2000)

        for selector in config.post_selectors:
            report["post_selectors"][selector] = page.locator(selector).count()

        first_post = None
        for selector in config.post_selectors:
            locator = page.locator(selector)
            if locator.count() > 0:
                first_post = locator.first
                break

        if first_post is not None:
            for selector in config.title_selectors:
                report["title_selectors"][selector] = first_post.locator(selector).count()
            for selector in config.content_selectors:
                report["content_selectors"][selector] = first_post.locator(selector).count()
            for selector in config.author_selectors:
                report["author_selectors"][selector] = first_post.locator(selector).count()
            for selector in config.datetime_selectors:
                report["datetime_selectors"][selector] = first_post.locator(selector).count()
            for selector in config.comment_selectors:
                report["comment_selectors"][selector] = first_post.locator(selector).count()

        out_dir = config.output_dir / "debug"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / "selector_probe_report.json"
        out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

        context.close()
        browser.close()

    print(f"selector probe saved: {out_file}")


if __name__ == "__main__":
    probe_selectors()

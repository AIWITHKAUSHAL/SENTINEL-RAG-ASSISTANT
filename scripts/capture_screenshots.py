"""Capture actual rendered API output. Optional dependency: playwright + Chromium."""

import argparse
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent


def main():
    """Verify the rendered investigation flows and save screenshots and browser checks."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    args = parser.parse_args()
    target = ROOT / "docs/screenshots"
    target.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1060}, device_scale_factor=1)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(args.base_url)
        page.locator("#result").wait_for(state="visible", timeout=30000)
        page.wait_for_function("document.getElementById('hit').textContent !== '—'")
        page.evaluate("document.fonts.ready")
        assert page.locator("#error").is_hidden()
        page.screenshot(path=str(target / "investigation.png"), full_page=True)
        # Exercise replay switching and full-chunk inspection without paying for a new LLM call.
        page.select_option("#sample", "TX_0000082051")
        page.wait_for_function("document.getElementById('case-id').textContent === 'TX_0000082051'")
        page.locator(".source details").first.locator("summary").click()
        assert page.locator(".source details").first.get_attribute("open") is not None
        page.screenshot(path=str(target / "source-evidence.png"), full_page=True)
        page.locator("#transaction").fill("invalid")
        page.locator("#explain").click()
        assert page.locator("#error").is_visible()
        page.locator("#sample").select_option("TX_0000082299")
        page.wait_for_function("document.getElementById('case-id').textContent === 'TX_0000082299'")
        page.set_viewport_size({"width": 390, "height": 844})
        page.screenshot(path=str(target / "mobile.png"), full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.set_viewport_size({"width": 1440, "height": 1000})
        page.goto(args.base_url + "/docs")
        page.get_by_role("button", name="POST /explain").first.click()
        page.screenshot(path=str(target / "api-reference.png"), full_page=True)
        assert not errors, errors
        (ROOT / "docs/browser-check.json").write_text(
            json.dumps(
                {
                    "desktop": "1440x1060",
                    "mobile": "390x844",
                    "page_errors": errors,
                    "checks": [
                        "saved live response rendered",
                        "validation case switching",
                        "full source inspection",
                        "invalid ID rejected in UI",
                        "no mobile horizontal overflow",
                        "OpenAPI route displayed",
                    ],
                },
                indent=2,
            )
            + "\n"
        )
        browser.close()
    print("Captured investigation, source evidence, mobile and API screenshots.")


if __name__ == "__main__":
    main()

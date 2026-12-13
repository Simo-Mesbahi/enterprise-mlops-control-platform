"""Exercise the recruiter UI and edge model using Chromium through Playwright."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        executable = os.getenv("MLOPS_CHROMIUM")
        launch_flags = ["--no-sandbox"]
        if os.getenv("MLOPS_CHROMIUM_RESTRICTED") == "1":
            launch_flags += [
                "--no-proxy-server",
                "--no-zygote",
                "--single-process",
                "--disable-gpu",
            ]
        browser = playwright.chromium.launch(executable_path=executable, args=launch_flags)
        page = browser.new_page(viewport={"width": 1440, "height": 1000}, device_scale_factor=1)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(args.url, wait_until="domcontentloaded")
        expect(page.get_by_role("heading", name="MLOps overview")).to_be_visible()
        expect(page.get_by_role("heading", name="Forecast evaluation")).to_be_visible()
        expect(page.get_by_text("Inference live")).to_be_visible()
        if args.screenshots:
            page.screenshot(path=args.screenshots / "mlops-overview.png", full_page=True)
        page.get_by_role("link", name="Model registry").click()
        expect(page.get_by_text("Challenger", exact=True)).to_be_visible()
        page.get_by_role("link", name="Monitoring").click()
        expect(page.get_by_text("False-positive rate")).to_be_visible()
        if args.screenshots:
            page.screenshot(path=args.screenshots / "mlops-monitoring.png", full_page=True)
        page.get_by_role("link", name="API playground").click()
        page.get_by_role("button", name="Run forecast").click()
        expect(page.locator("pre")).to_contain_text('"model_version":')
        current = page.locator("pre").text_content()
        assert '"forecast":' in current and '"artifact_sha256":' in current
        page.get_by_role("button", name="FR", exact=True).click()
        expect(page.get_by_role("heading", name="Essai de l’API")).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(args.url, wait_until="domcontentloaded")
        expect(page.get_by_role("heading", name="MLOps overview")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        if args.screenshots:
            page.screenshot(path=args.screenshots / "mlops-mobile.png", full_page=True)
        assert not errors, errors
    print("Playwright: overview, registry, monitoring, real inference, French and mobile passed.")


if __name__ == "__main__":
    main()

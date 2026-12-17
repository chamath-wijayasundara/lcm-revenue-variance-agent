"""Browser smoke test against a fresh, running workbench and worker."""

import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

fixtures = Path(__file__).resolve().parents[2] / "docs/Synthetic Data"
with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_page()
    page.goto(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173")
    page.get_by_role("button", name="Imports").click()
    actual = next((fixtures / "Actual Revenue").glob("*Apr*"))
    for kind, path in [("plan", fixtures / "AOP 2026.xlsx"), ("actual", actual)]:
        page.get_by_label("Dataset").select_option(kind)
        page.get_by_label("Excel workbook").set_input_files(path)
        page.get_by_role("button", name="Validate upload").click()
        page.get_by_role("checkbox", name="Confirm activation").check(timeout=30_000)
        page.get_by_role("button", name="Activate workbook").click()
        expect(page.get_by_role("button", name=path.name + " active")).to_be_visible(timeout=30_000)
    page.get_by_role("button", name="Variances").click()
    page.get_by_label("Fiscal month").fill("2026-04")
    page.get_by_label("Customer").fill("Metro Agro")
    page.get_by_role("button", name="Metro Agro LLC").click()
    expect(page.get_by_role("heading", name="Metro Agro LLC")).to_be_visible()
    expect(page.get_by_text("−73,229.04")).to_be_visible()
    expect(page.get_by_role("link", name="Sheet1!I20")).to_be_visible()
    browser.close()

"""Smoke-check the current landing and authenticated screens over local HTTP."""
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = os.getenv("CSAI_SMOKE_URL", "http://127.0.0.1:3000")
OUT = Path(os.getenv("CSAI_SMOKE_OUTPUT", Path(__file__).resolve().parents[1] / "verification"))


def check_layout(browser, width):
    page = browser.new_page(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(7000)
    page.goto(BASE, wait_until="networkidle")
    expect(page.get_by_role("heading", name="나처럼 상담하는 AI", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Google로 시작하기")).to_be_visible()
    expect(page.locator(".unify-path")).to_have_count(2)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=str(OUT / f"live_landing_{width}.png"), full_page=True)

    page.goto(BASE + "/auth/demo", wait_until="networkidle")
    if page.locator("#policy-all").is_visible():
        page.locator("#policy-all").check()
        page.get_by_role("button", name="확인하고 계속하기").click()
    page.locator(".layout main").wait_for()
    page.goto(BASE + "/#education", wait_until="networkidle")
    expect(page.get_by_role("heading", name="AI 교육시키기", exact=True)).to_be_visible()
    expect(page.locator("[data-education-method]")).to_have_count(6)
    page.locator("#training-text").fill("교육 초안 보존 확인")
    page.locator('[data-education-method="file"]').click()
    expect(page.locator("#training-materials")).to_be_visible()
    page.locator('[data-education-method="website"]').click()
    expect(page.locator("#education-url")).to_be_visible()
    page.locator("#education-url").fill("https://example.com")
    page.locator('[data-education-method="memory"]').click()
    expect(page.locator("#memory-file")).to_be_visible()
    page.locator('[data-education-method="direct"]').click()
    expect(page.locator("#training-text")).to_have_value("교육 초안 보존 확인")
    page.locator('[data-education-method="website"]').click()
    expect(page.locator("#education-url")).to_have_value("https://example.com")
    page.locator('[data-education-method="direct"]').click()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=str(OUT / f"live_education_{width}.png"), full_page=True)

    nav = page.locator(".app-sidebar").get_by_role("button", name="채팅창 미리보기", exact=True)
    if not nav.is_visible():
        page.get_by_role("button", name="메뉴 열기").click()
    nav.click()
    expect(page.get_by_role("heading", name="채팅창 미리보기", exact=True)).to_be_visible()
    composer = page.locator("#msg")
    composer.focus()
    expect(composer).to_be_focused()
    composer.fill("예약 문의")
    expect(composer).to_have_value("예약 문의")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=str(OUT / f"live_chat_{width}.png"))
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for width in (1365, 390):
            check_layout(browser, width)
    print("PASS: desktop and mobile landing, education draft, navigation and chat input")

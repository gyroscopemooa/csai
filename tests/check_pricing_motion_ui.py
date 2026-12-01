"""Check package coverage and animated selections in the local pricing UI."""
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

base = os.getenv("CSAI_SMOKE_URL", "http://127.0.0.1:3000")
output = Path(os.getenv("CSAI_SMOKE_OUTPUT", Path(__file__).resolve().parents[1] / "verification"))
output.mkdir(parents=True,exist_ok=True)
shot = output / "pricing_package_selected.png"
def assert_quote(page,base,package):
    response=page.request.post(base+"/api/billing/quote",data={
        "kind":"subscription","plan":"lite","addons":[package],
    })
    assert response.ok,response.text()
    assert f"{response.json()['amount']:,}원" in page.locator("#quote-price").inner_text()


with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1365, "height": 900})
    page.goto(base + "/auth/demo", wait_until="networkidle")
    if page.get_by_role("heading", name="서비스 정책 확인").count():
        for key in ("terms", "privacy", "ai", "dpa"):
            page.locator("#policy-" + key).check()
        page.get_by_role("button", name="확인하고 계속하기").click()
    page.goto(base + "/#pricing", wait_until="networkidle")
    page.get_by_role("heading", name="맞춤 구독 구성").wait_for()
    page.locator('[data-price-key="package-booking_pack"]').click()
    covered = page.locator('[data-price-key="addon-calendar"]')
    assert "is-covered" in covered.get_attribute("class")
    assert covered.locator("input").is_disabled()
    page.wait_for_function("parseFloat(document.querySelector('[data-price-key=\"addon-calendar\"] .price-strike').style.width) > 95")
    assert_quote(page,base,"booking_pack")
    page.locator('[data-price-key="package-all"]').click()
    assert not page.locator('[data-price-key="package-booking_pack"] input').is_checked()
    assert_quote(page,base,"all")
    assert "is-covered" in page.locator('[data-price-key="addon-calendar"]').get_attribute("class")
    assert "is-covered" not in page.locator('[data-price-key="addon-external_api"]').get_attribute("class")
    page.locator(".price-task-package").first.locator("summary").click()
    assert page.locator(".price-task-children>div").count() > 0
    page.screenshot(path=str(shot), full_page=True)
    page.locator('[data-price-key="package-customer_pack"]').click()
    assert not page.locator('[data-price-key="package-all"] input').is_checked()
    assert_quote(page,base,"customer_pack")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    browser.close()
print("PASS: package coverage, strike spring, quote, mobile width")

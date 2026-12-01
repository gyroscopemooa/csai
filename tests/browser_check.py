"""Verify education, public chat and booking through a real local browser."""
import os
import socket
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def request(context, base, path, data=None, method="GET"):
    response = context.fetch(base + path, method=method, data=data)
    assert response.ok, (path, response.status, response.text())
    return response.json()


def verify(base):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        admin = browser.new_page(viewport={"width": 1440, "height": 900})
        customer = browser.new_page(viewport={"width": 390, "height": 844})
        errors = []
        for page in (admin, customer):
            page.set_default_timeout(7000)
            page.on("pageerror", lambda error: errors.append(str(error)))

        def admin_api(path, data=None, method="GET"):
            return request(admin.request, base, path, data, method)

        admin.goto(base + "/auth/demo", wait_until="networkidle")
        if admin.locator("#policy-all").is_visible():
            admin.locator("#policy-all").check()
            admin.get_by_role("button", name="확인하고 계속하기").click()
        admin.locator(".layout main").wait_for()
        admin.goto(base + "/#education")
        admin.get_by_role("button", name="모범 답변", exact=False).click()
        question = "은하수 키트 배송 기간은?"
        answer = "은하수 키트는 출고 후 7영업일이 걸립니다."
        admin.locator("#faq-q").fill(question)
        admin.locator("#faq-a").fill(answer)
        admin.get_by_role("button", name="교육 비용 확인", exact=True).click()
        admin.get_by_role("button", name="교육 시작", exact=True).click()
        publish = admin.get_by_role("button", name="승인 및 상담에 반영")
        expect(publish).to_be_visible()

        admin_api("/api/demo/billing", {"plan": "lite", "addons": ["auto_booking", "change_booking"]}, "POST")
        policies = admin_api("/api/policies/status")
        admin_api("/api/policies/automation-ack", {
            "version": policies["version"], "errors": True, "accuracy": True, "approval": True,
        }, "POST")
        admin_api("/api/settings", {
            "enabled": True, "closed_days": [], "modes": {"booking": "auto", "change": "manual"},
            "fields": [{"key": "name", "label": "고객명", "type": "text", "required": True}],
        }, "PATCH")
        me = admin_api("/api/me")
        customer.goto(base + "/c/" + me["slug"], wait_until="networkidle")

        def chat(message):
            customer.locator("#msg").fill(message)
            with customer.expect_response("**/api/chat") as pending:
                customer.get_by_role("button", name="전송", exact=True).click()
            assert pending.value.ok, pending.value.text()
            return pending.value.json()

        assert chat(question)["reply"] != answer
        publish.click()
        expect(admin.get_by_text("반영 완료", exact=False).first).to_be_visible()
        assert chat(question)["reply"] == answer
        expect(customer.get_by_text(answer, exact=True)).to_be_visible()

        date = (datetime.now(ZoneInfo("Asia/Seoul")).date() + timedelta(days=5)).isoformat()
        chat(f"{date} 14:00 예약\n고객명: 검증고객")
        expect(customer.locator("#booking-name")).to_have_value("검증고객")
        expect(customer.locator("#booking-time")).to_have_value("14:00")
        customer.get_by_role("button", name="예약 내용 확인").click()
        expect(customer.get_by_role("heading", name="예약 내용 최종 확인")).to_be_visible()
        with customer.expect_response("**/api/booking/*/confirm") as confirmed:
            customer.get_by_role("button", name="확정 요청").click()
        assert confirmed.value.ok, confirmed.value.text()
        booking = confirmed.value.json()
        assert booking["status"] == "confirmed"

        admin.goto(base + "/#calendar", wait_until="networkidle")
        admin.reload(wait_until="networkidle")
        day = admin.locator(f'#db-calendar [data-date="{date}"]')
        if not day.count():
            admin.get_by_role("button", name="다음 달").click()
        day.focus()
        admin.keyboard.press("Enter")
        expect(admin.locator("#calendar-results").get_by_text("검증고객")).to_be_visible()

        customer.get_by_role("button", name="내 예약 보기", exact=True).click()
        expect(customer.get_by_text("고객명: 검증고객", exact=True)).to_be_visible()
        customer.get_by_role("button", name="변경 요청", exact=True).click()
        date_input = customer.get_by_label("변경할 날짜")
        submit = customer.get_by_role("button", name="확인 및 요청")
        expect(submit).to_be_disabled()
        date_input.fill("2000-01-01")
        expect(customer.get_by_text("변경 가능한 시간이 없습니다")).to_be_visible()
        expect(submit).to_be_disabled()
        availability_url = "**/api/booking/availability"
        customer.route(availability_url, lambda route: route.fulfill(status=503, json={"detail": "일시적인 조회 오류"}))
        date_input.fill(date)
        expect(customer.get_by_text("일시적인 조회 오류")).to_be_visible()
        expect(submit).to_be_disabled()
        customer.unroute(availability_url)
        customer.get_by_role("button", name="다시 조회").click()
        expect(date_input).to_be_focused()
        slots = customer.get_by_label("변경할 시간")
        expect(slots.locator('option[value="14:00"]')).to_have_count(0)
        expect(submit).to_be_disabled()
        slots.select_option("15:00")
        expect(submit).to_be_enabled()
        submit.click()
        expect(customer.get_by_text("변경 요청: 승인 대기", exact=True)).to_be_visible()
        assert customer.evaluate("document.documentElement.scrollWidth <= innerWidth")

        def approve(action):
            admin.reload(wait_until="networkidle")
            task = admin.locator("#calendar-change-task")
            row = task.locator(".line").filter(has_text=action)
            button = row.get_by_role("button", name="승인", exact=True)
            if not button.is_visible():
                task.locator("summary").click()
            with admin.expect_response("**/api/booking-changes/*") as result:
                button.click()
            assert result.value.ok, result.value.text()

        approve("일정 변경 요청")
        changed = next(item for item in admin_api("/api/bookings") if item["id"] == booking["id"])
        assert datetime.fromisoformat(changed["start"]).astimezone(ZoneInfo("Asia/Seoul")).hour == 15
        customer.once("dialog", lambda dialog: dialog.accept())
        customer.get_by_role("button", name="복구 코드 발급", exact=True).click()
        code = customer.locator("#recovery-issued").input_value()
        recovered = browser.new_page(viewport={"width": 390, "height": 844})
        recovered.on("pageerror", lambda error: errors.append(str(error)))
        recovered.goto(base + "/c/" + me["slug"], wait_until="networkidle")
        recovered.locator(".customer-chat-tools summary").click()
        recovered.get_by_role("button", name="내 예약 확인").click()
        recovered.get_by_role("button", name="다른 기기 예약 불러오기").click()
        recovered.locator("#recovery-code").fill(code)
        recovered.get_by_role("button", name="예약 불러오기", exact=True).click()
        expect(recovered.get_by_text("고객명: 검증고객", exact=True)).to_be_visible()
        customer.get_by_role("button", name="닫기", exact=True).click()
        customer.get_by_role("button", name="내 예약 보기", exact=True).click()
        expect(customer.get_by_text("이 브라우저 세션에 등록된 예약이 없습니다.")).to_be_visible()
        recovered.get_by_role("button", name="취소 요청", exact=True).click()
        recovered.get_by_role("button", name="확인 및 요청", exact=True).click()
        expect(recovered.get_by_text("취소 요청: 승인 대기", exact=True)).to_be_visible()
        approve("취소 요청")
        cancelled = next(item for item in admin_api("/api/bookings") if item["id"] == booking["id"])
        assert cancelled["status"] == "cancelled"
        assert not errors, errors
    print("PASS: education publication, public chat, booking shortcut, available times, approval and cancellation")


def main():
    with TemporaryDirectory(prefix="csai-browser-") as folder, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        os.environ.update(
            DATA_DIR=folder, APP_URL=base, CSAI_DB_BACKEND="sqlite", DEMO_MODE="1",
            SHARED_TEST_MODE="0", OPENAI_API_KEY="", ENABLE_BACKGROUND_WORKER="0",
            PYTHON_DOTENV_DISABLED="1",
        )
        sys.path.insert(0, str(ROOT))
        import uvicorn
        from app import app

        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started, "The local browser test server did not start."
            verify(base)
        finally:
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == "__main__":
    main()

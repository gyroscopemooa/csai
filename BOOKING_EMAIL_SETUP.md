# 외부 예약 이메일 수신 — 1차 구현

현재 제공: 사업자별 고유 수신 전용 주소, Cloudflare Email Worker, HMAC-SHA256 서명 검증, 5분 재전송 검증, 계정별 처리 권한 확인, 메시지 중복 확인 및 구조화된 예약 정보 후보 기록. 원본/첨부파일은 저장하지 않고 메일을 발송하지 않습니다. HTML-only 메일은 미분석 상태가 될 수 있습니다.

수신 후 검토: 사업주가 공식 플랫폼의 실제 예약번호와 상태를 별도로 확인하고 일정을 등록·변경·취소할 수 있습니다. 동일 사업자·플랫폼·예약번호 중복 등록을 차단합니다. 수신 후보 자동 확정은 하지 않습니다. 공급사별 API·공식 발신처 자동 검증, 무인 일정 등록·취소, 고객용 예약 알림은 아직 미제공입니다.

## 연결 절차
1. 기존 업무용 메일 MX를 덮어쓰지 않도록 수신 도메인과 전용 기본 주소를 선정합니다.
2. Cloudflare Email Routing에서 기본 주소(예: booking@설정한 도메인)를 Worker로 연결하고 plus addressing 동작을 실계정에서 확인합니다. 다른 메일 서비스의 DNS는 변경하지 않습니다.
3. cloudflare/booking-email-worker.js를 Worker의 email handler로 배포합니다. HTTPS 운영 서버의 /api/webhooks/booking-email 주소를 BOOKING_WEBHOOK_URL에 설정합니다.
4. 안전하게 생성한 32자 이상의 비밀값을 Worker secret BOOKING_INBOUND_SECRET 및 CS AI 서버에 동일하게 설정합니다. CS AI에는 BOOKING_INBOUND_ADDRESS 기본 주소도 설정합니다.
5. 외부 예약 자동화 권한으로 설정 > 이메일 설정에서 주소 생성 및 복사를 확인합니다.
6. 외부 플랫폼에서 실제 테스트 이메일을 보내고 수신 후보, 서명 위조 차단, 주소 분리, 중복 및 미결제 처리 상태를 검수합니다. 일일 100건 및 원본 512KiB 개발 제한을 부하 검증 후 조정합니다.

공식 문서: https://developers.cloudflare.com/email-service/api/route-emails/email-handler/
실제 Cloudflare/DNS 변경 또는 발송은 아직 하지 않았습니다.

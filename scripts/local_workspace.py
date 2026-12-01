"""Start a loopback-only administrator session for an existing CSAI workspace."""

import argparse
import hashlib
import json
import os
import secrets
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
SESSION_SECONDS = 8 * 60 * 60


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=3002)
    parser.add_argument("--email", help="Select an administrator from OPERATOR_EMAILS")
    args = parser.parse_args()
    origin = f"http://127.0.0.1:{args.port}"
    authority = f"127.0.0.1:{args.port}"
    os.environ["APP_URL"] = origin
    os.environ["ENABLE_BACKGROUND_WORKER"] = "0"
    sys.path.insert(0, str(ROOT))

    from fastapi import HTTPException, Request
    from fastapi.responses import HTMLResponse, JSONResponse
    from app import app
    from store import DB_BACKEND, OPERATOR_EMAILS, db, now, rows, uid

    if DB_BACKEND != "postgres":
        parser.error("The existing Postgres connection is required.")
    email = args.email.strip().lower() if args.email else next(iter(OPERATOR_EMAILS), "")
    if email not in OPERATOR_EMAILS or (not args.email and len(OPERATOR_EMAILS) != 1):
        parser.error("Choose one configured administrator with --email.")

    def workspaces(connection):
        return rows(
            connection,
            "SELECT id FROM workspace WHERE owner LIKE 'google:%' AND lower(owner_email)=? LIMIT 2",
            (email,),
        )

    with db() as connection:
        matches = workspaces(connection)
    if len(matches) != 1:
        parser.error("Exactly one existing Google administrator workspace must match.")
    workspace_id = matches[0]["id"]

    key = secrets.token_urlsafe(32)
    key_digest = hashlib.sha256(key.encode()).digest()
    expires = time.monotonic() + 120
    lock = threading.Lock()
    used = False
    login_path = "/auth/local-workspace"

    def check_loopback(request):
        if (
            request.client is None
            or request.client.host != "127.0.0.1"
            or request.headers.get("host") != authority
        ):
            raise HTTPException(status_code=403)

    @app.get(login_path, include_in_schema=False)
    def login_page(request: Request):
        check_loopback(request)
        nonce = secrets.token_urlsafe(16)
        return HTMLResponse(
            """<!doctype html><html lang="ko"><meta charset="utf-8">
<title>CS AI 로컬 관리자</title><p id="status" role="status">관리자 세션 연결 중…</p>
<script nonce=NONCE>
const key = location.hash.slice(1);
history.replaceState(null, "", location.pathname);
const status = document.getElementById("status");
if (!key) {
  status.textContent = "실행 스크립트에서 연 로그인 창을 사용하세요.";
} else {
  fetch(location.pathname, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({key})
  }).then(response => {
    if (!response.ok) throw new Error();
    location.replace("/#dashboard");
  }).catch(() => {
    status.textContent = "로그인 링크가 만료되었거나 이미 사용됐습니다. 실행 스크립트를 다시 시작하세요.";
  });
}
</script></html>""".replace("NONCE", json.dumps(nonce)),
            headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": (
                    f"default-src 'none'; script-src 'nonce-{nonce}'; connect-src 'self'; "
                    "base-uri 'none'; frame-ancestors 'none'"
                ),
            },
        )

    @app.post(login_path, include_in_schema=False)
    def create_session(request: Request, body: dict):
        nonlocal used
        check_loopback(request)
        if request.headers.get("origin") != origin:
            raise HTTPException(status_code=403)
        supplied = hashlib.sha256(str(body.get("key", "")).encode()).digest()
        with lock:
            if used or time.monotonic() >= expires or not secrets.compare_digest(key_digest, supplied):
                raise HTTPException(status_code=401)
            token = uid()
            with db(True) as connection:
                matches = workspaces(connection)
                if len(matches) != 1 or matches[0]["id"] != workspace_id:
                    raise HTTPException(status_code=403)
                connection.execute(
                    "INSERT INTO session VALUES(?,?,?)",
                    (token, workspace_id, now() + SESSION_SECONDS),
                )
            used = True
        response = JSONResponse({"ok": True})
        response.set_cookie("csai_session", token, httponly=True, samesite="lax", max_age=SESSION_SECONDS)
        return response

    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=args.port, access_log=False, proxy_headers=False)
    )

    def open_login():
        while not server.started and not server.should_exit and time.monotonic() < expires:
            time.sleep(0.05)
        if server.started:
            webbrowser.open(f"{origin}{login_path}#{key}")

    threading.Thread(target=open_login, daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()

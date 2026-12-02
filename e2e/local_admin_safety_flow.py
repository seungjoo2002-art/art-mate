"""로컬 전체 스택 E2E — v1.6.2 운영자 AI 안전 신고 화면 (실제 외부 호출 없음).

학생 신고 접수 + 자동(자해 위험) 신고 → 운영자 앱 알림 → /admin/ai-safety 목록·상세 → 검토 중 → 처리 완료.
학생은 화면·API 모두 차단. 스크린샷: <out>/{desktop,mobile}-admin-*.png

    PSQL=.../psql python -X utf8 e2e/local_admin_safety_flow.py e2e-out/tokens.json e2e-out/admin <postgres url>
"""

import json
import sys
import time
import uuid
from pathlib import Path

import httpx
import os
import subprocess
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8010"
FRONT = "http://127.0.0.1:4175"
API = f"{BASE}/api/v1"
TOK = json.load(open(sys.argv[1], encoding="utf-8"))
OUT = Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
DB = sys.argv[3]
results: list[tuple[str, bool]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok))
    print(("[PASS] " if ok else "[FAIL] ") + name + (f" — {detail}" if detail else ""), flush=True)


def h(user: str) -> dict:
    return {"Authorization": f"Bearer {TOK[user]['token']}"}


def session(user: str) -> dict:
    t = TOK[user]
    return {
        "access_token": t["token"], "refresh_token": "e2e", "expires_at": t["exp"],
        "expires_in": t["exp"] - int(time.time()), "token_type": "bearer",
        "user": {"id": t["id"], "aud": "authenticated", "role": "authenticated",
                 "email": f"{user}@e2e.invalid", "app_metadata": {}, "user_metadata": {},
                 "created_at": "2026-11-16T00:00:00Z"},
    }


def ensure_profile(user: str, name: str) -> None:
    r = httpx.get(f"{API}/users/me", headers=h(user))
    if r.status_code != 200 or not r.json().get("profile"):
        httpx.post(f"{API}/users/me", headers=h(user), json={"display_name": name, "user_type": "STUDENT"})
    httpx.patch(f"{API}/users/me", headers=h(user), json={"practical_type": "BASIC_DESIGN"})


ensure_profile("student", "학생")
ensure_profile("admin", "운영자")
# 운영자 지정은 DB에서 (운영과 같은 방식). 자동 감지(자해 위험) 신고 1건 — 원문 없이 분류만
SQL = (
    f"UPDATE profiles SET user_type = 'ADMIN' WHERE id = '{TOK['admin']['id']}';"
    "INSERT INTO ai_safety_reports (id, user_id, source, target_type, reason, categories, status)"
    f" VALUES ('{uuid.uuid4()}', '{TOK['student']['id']}', 'AUTO', 'FEEDBACK_SUMMARY',"
    " 'SELF_HARM_RISK', ARRAY['self-harm/intent'], 'OPEN');"
)
subprocess.run([os.environ["PSQL"], "-qc", SQL, DB], check=True)

r = httpx.post(f"{API}/ai-safety-reports", headers=h("student"), json={
    "target_type": "MOCK_EXAM", "target_id": str(uuid.uuid4()), "reason": "WRONG", "note": "작품과 맞지 않아요"})
check("학생 신고 접수 201", r.status_code == 201, str(r.status_code))
check("학생: 운영자 목록 API 403", httpx.get(f"{API}/admin/ai-safety-reports", headers=h("student")).status_code == 403)
notes = httpx.get(f"{API}/notifications", headers=h("admin")).json()
check("운영자 앱 알림 (AI_SAFETY_REPORT)", any(n["type"] == "AI_SAFETY_REPORT" for n in notes.get("items", [])))

CORS = {"Access-Control-Allow-Origin": "*"}
with sync_playwright() as p:
    b = p.chromium.launch()
    for vp, size in (("desktop", {"width": 1280, "height": 900}), ("mobile", {"width": 390, "height": 844})):
        for user in ("student", "admin"):
            ctx = b.new_context(viewport=size, is_mobile=vp == "mobile", locale="ko-KR")
            ctx.add_init_script(
                f"localStorage.setItem('sb-e2e-project-auth-token', {json.dumps(json.dumps(session(user)))})")
            ctx.route("**/e2e-project.supabase.co/**", lambda r: r.fulfill(
                status=200, content_type="application/json", body="{}", headers=CORS))
            page = ctx.new_page()
            page.goto(f"{FRONT}/admin/ai-safety", wait_until="networkidle")
            if user == "student":
                page.wait_for_selector("text=운영자만 볼 수 있어요", timeout=20000)
                check(f"{vp} 학생은 운영자 화면 차단", True)
                ctx.close()
                continue
            page.wait_for_selector("text=AI 안전 신고", timeout=20000)
            page.get_by_role("tab", name="전체").click()
            page.wait_for_selector("text=자해 위험 신호 (자동)")
            page.screenshot(path=str(OUT / f"{vp}-admin-list.png"), full_page=True)
            check(f"{vp} 목록: 자동(자해 위험)·학생 신고 표시", page.get_by_text("작품·내용과 맞지 않음").count() > 0)
            page.get_by_text("자해 위험 신호 (자동)").first.click()
            page.wait_for_selector("text=감지 분류")
            check(f"{vp} 상세: 감지 분류 표시", page.get_by_text("self-harm/intent").count() > 0)
            if vp == "desktop":
                page.get_by_role("button", name="검토 중으로").click()
                page.wait_for_function("document.body.innerText.includes('검토 중')")
                page.get_by_label("처리 메모").fill("학원에 연락함 (E2E)")
                page.get_by_role("button", name="처리 완료").click()
                page.wait_for_timeout(800)
                page.screenshot(path=str(OUT / f"{vp}-admin-detail.png"), full_page=True)
            else:
                page.screenshot(path=str(OUT / f"{vp}-admin-detail.png"), full_page=True)
            ctx.close()
    b.close()

rows = httpx.get(f"{API}/admin/ai-safety-reports?status=RESOLVED", headers=h("admin")).json()
check("처리 완료 상태·메모 저장", rows["total"] >= 1 and rows["items"][0]["resolution_note"] == "학원에 연락함 (E2E)")
print(f"{sum(ok for _, ok in results)}/{len(results)} passed")

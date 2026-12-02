"""로컬 전체 스택 E2E — v1.6.3 미성년자 AI 동의·연령 고정·마이페이지 동의 기록 (외부 호출 없음).

미성년자(만 17세) 계정: 동의 화면 안내문 + 필수 체크 2개(기본 해제, 둘 다 선택해야 제출) → 동의 기록, 외부 AI는
'이용 제한' 안내 → 마이페이지 > 설정에 동의 일시·연령 구간·버전·상태와 철회 → 생년월 고정(다른 값 거절) →
철회. 성장 분석·홈 화면 캡처. 스크린샷: <out>/{desktop,mobile}-*.png

    python -X utf8 e2e/local_minor_consent_flow.py e2e-out/tokens.json e2e-out/minor
"""

import datetime as dt
import json
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8010"
FRONT = "http://127.0.0.1:4175"
API = f"{BASE}/api/v1"
TOK = json.load(open(sys.argv[1], encoding="utf-8"))
OUT = Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
USER = "other"  # 다른 흐름이 동의를 만들지 않은 계정
results: list[tuple[str, bool]] = []
CORS = {"Access-Control-Allow-Origin": "*"}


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


r = httpx.get(f"{API}/users/me", headers=h(USER))
if r.status_code != 200 or not r.json().get("profile"):
    httpx.post(f"{API}/users/me", headers=h(USER), json={"display_name": "미성년 학생", "user_type": "STUDENT"})
httpx.patch(f"{API}/users/me", headers=h(USER), json={"practical_type": "BASIC_DESIGN"})
for p in ("FEEDBACK_SUMMARY", "GROWTH_COACHING", "VISUAL_CRITIQUE", "MOCK_EXAM_COMPARISON"):
    httpx.delete(f"{API}/ai-processing-consents/me", params={"purpose": p}, headers=h(USER))

minor_year = str(dt.date.today().year - 17)
with sync_playwright() as pw:
    b = pw.chromium.launch()
    for vp, size in (("mobile", {"width": 390, "height": 844}), ("desktop", {"width": 1280, "height": 900})):
        ctx = b.new_context(viewport=size, is_mobile=vp == "mobile", locale="ko-KR", timezone_id="Asia/Seoul")
        ctx.add_init_script(
            f"localStorage.setItem('sb-e2e-project-auth-token', {json.dumps(json.dumps(session(USER)))})")
        ctx.route("**/e2e-project.supabase.co/**", lambda rt: rt.fulfill(
            status=200, content_type="application/json", body="{}", headers=CORS))
        page = ctx.new_page()
        purpose = "VISUAL_CRITIQUE" if vp == "mobile" else "GROWTH_COACHING"
        page.goto(f"{FRONT}/ai-consent?purpose={purpose}", wait_until="networkidle")
        page.wait_for_selector("text=태어난 해", timeout=30000)
        if vp == "mobile":
            page.get_by_label("태어난 해").select_option(minor_year)
            page.get_by_label("태어난 달").select_option("01")
            page.wait_for_selector("text=미성년자는 부모 또는 법정대리인의 동의가 필요합니다")
            boxes = page.get_by_role("checkbox")
            check(f"{vp} 미성년자 안내문 표시", True)
            labels = ["부모 또는 법정대리인에게 AI 기능 이용에 대한 동의를 받았습니다.",
                      "AI 기능 이용 및 개인정보 처리 안내를 확인했습니다."]
            check(f"{vp} 필수 체크 2개 기본 해제",
                  all(not page.get_by_label(t).is_checked() for t in labels))
            page.get_by_text("위 내용을 확인했고", exact=False).first.click()
            submit = page.get_by_role("button", name="동의", exact=False).last
            check(f"{vp} 필수 체크 전 제출 불가", submit.is_disabled())
            page.screenshot(path=str(OUT / f"{vp}-minor-consent.png"), full_page=True)
            for t in labels:
                page.get_by_text(t).click()
            check(f"{vp} 필수 체크 후 제출 가능", submit.is_enabled())
            submit.click()
            page.wait_for_selector("text=보호자 동의 확인 방식을 준비 중", timeout=20000)
            check(f"{vp} 미성년자 외부 AI 이용 제한 안내", True)
            page.screenshot(path=str(OUT / f"{vp}-minor-consent-result.png"), full_page=True)
        else:
            # 데스크톱: 생년월이 고정되어 선택 칸이 잠김
            check(f"{vp} 저장된 생년월 고정(선택 칸 잠김)", page.get_by_label("태어난 해").is_disabled())
            page.screenshot(path=str(OUT / f"{vp}-minor-consent-locked.png"), full_page=True)
        page.goto(f"{FRONT}/my/settings", wait_until="networkidle")
        page.wait_for_selector("text=AI 수정본 (작품 이미지)", timeout=30000)
        page.wait_for_timeout(1500)
        txt = page.inner_text("body")
        check(f"{vp} 마이페이지: 동의 기록·연령 구간·버전 표시",
              "이용 제한" in txt and "만 14~18세" in txt and "동의서" in txt)
        check(f"{vp} 마이페이지: 합격작 비교 동의 항목", "실기 모의고사 합격작 비교" in txt)
        page.screenshot(path=str(OUT / f"{vp}-mypage-settings.png"), full_page=True)
        for path, name, expect in (("/archive?tab=report", "growth", "성장"), ("/home", "home", "아카이브"), ("/my", "mypage", "나의 입시 정보"), ("/archive", "archive", "아카이브")):
            page.goto(f"{FRONT}{path}", wait_until="networkidle")
            try:  # 앱 첫 로딩 영상(부팅 스플래시)이 끝날 때까지
                page.wait_for_function("t => document.body.innerText.includes(t)", arg=expect, timeout=20000)
            except Exception:
                pass
            page.wait_for_timeout(1000)
            page.screenshot(path=str(OUT / f"{vp}-{name}.png"), full_page=True)
            body = page.inner_text("body")
            check(f"{vp} {path} 화면", expect in body and "페이지를 찾을 수 없어요" not in body, " ".join(body[:60].split()))
        ctx.close()
    b.close()

# 서버: 생년월을 바꿔 우회 불가 · 철회
v = httpx.get(f"{API}/ai-processing-consents/me", params={"purpose": "FEEDBACK_SUMMARY"}, headers=h(USER)).json()
r = httpx.post(f"{API}/ai-processing-consents", headers=h(USER), json={
    "purpose": "FEEDBACK_SUMMARY", "policy_version": v["required_version"], "agreed": True,
    "birth_year_month": "2000-01"})
check("서버: 성인 생년월로 우회 시도 409 AI_AGE_LOCKED", r.status_code == 409 and r.json()["error"]["code"] == "AI_AGE_LOCKED")
d = httpx.delete(f"{API}/ai-processing-consents/me", params={"purpose": "VISUAL_CRITIQUE"}, headers=h(USER))
check("서버: 미성년자 동의 기록 철회 204", d.status_code == 204)
print(f"{sum(ok for _, ok in results)}/{len(results)} passed")

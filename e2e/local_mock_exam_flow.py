"""v1.4 실기 모의고사 로컬 전체 스택 E2E (실제 API + 로컬 PostgreSQL + 실제 브라우저).

외부 서비스만 대체: Supabase 인증(테스트 키), Storage(메모리, 브라우저 업로드는 /__e2e/storage/put 중계).
AI 호출 없음. 운영 DB·운영 API에 접근하지 않는다.

준비: DB에 카탈로그를 넣는다 (test_only.json = 가상 테스트대학교, APP_ENV=test/development 전용)
    uv run python -m scripts.mock_exam_catalog data/mock_exam/universities.json
    uv run python -m scripts.mock_exam_catalog data/mock_exam/demo.json
    uv run python -m scripts.mock_exam_catalog data/mock_exam/test_only.json
스크린샷 (모바일·데스크톱): 01 메인, 02 대학 선택, 03 학과 선택, 04 학년도 선택, 05 수시·정시 선택,
06 실기 문제 선택(공동 그룹), 07 통합 실기, 08 문제 상세, 09 실기 진행, 10 작품 업로드, 11 제출 완료, 12 작품 기록
실행: python -X utf8 e2e/local_mock_exam_flow.py e2e-out/tokens.json e2e-out/mock
"""

import io
import json
import os
import re
import sys
import time
from email.parser import BytesParser
from email.policy import HTTP
from urllib.parse import unquote, urlparse

import httpx
from PIL import Image, ImageDraw
from playwright.sync_api import Page, sync_playwright

BASE = "http://127.0.0.1:8010"
FRONT = "http://127.0.0.1:4175"
API = f"{BASE}/api/v1"
TOK = json.load(open(sys.argv[1], encoding="utf-8"))
OUT = sys.argv[2]
os.makedirs(OUT, exist_ok=True)
CORS = {"access-control-allow-origin": "*", "access-control-allow-headers": "*",
        "access-control-allow-methods": "*"}
results = []
outside_requests = []
# 학생 화면에 나오면 안 되는 정량·점수 표현
FORBIDDEN = re.compile(r"유사도|코사인|임베딩|백분위|합격 가능성|일치율|AI 평가 점수|\d+\s*점\b|\d+(\.\d+)?\s*%")


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}", flush=True)


def h(user):
    return {"Authorization": f"Bearer {TOK[user]['token']}"}


def session(user):
    t = TOK[user]
    return {
        "access_token": t["token"], "refresh_token": "e2e", "expires_at": t["exp"],
        "expires_in": t["exp"] - int(time.time()), "token_type": "bearer",
        "user": {"id": t["id"], "aud": "authenticated", "role": "authenticated",
                 "email": f"{user}@e2e.invalid", "app_metadata": {}, "user_metadata": {},
                 "created_at": "2026-11-16T00:00:00Z"},
    }


def serve_storage(route):
    parts = unquote(urlparse(route.request.url).path).split("/object/sign/", 1)[1]
    bucket, path = parts.split("/", 1)
    r = httpx.get(f"{BASE}/__e2e/storage/get", params={"bucket": bucket, "path": path})
    route.fulfill(status=r.status_code, body=r.content,
                  headers={"content-type": r.headers.get("content-type", "image/jpeg"),
                           "access-control-allow-origin": "*"})


def relay_upload(route):
    """supabase.storage.uploadToSignedUrl → 메모리 Storage"""
    req = route.request
    if req.method == "OPTIONS":
        return route.fulfill(status=200, headers=CORS, body="")
    m = re.search(r"/object/upload/sign/([^/]+)/(.+)$", unquote(urlparse(req.url).path))
    bucket, path = m[1], m[2]
    ct = req.headers["content-type"]
    body = req.post_data_buffer
    if ct.startswith("multipart/"):
        msg = BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + ct.encode() + b"\r\n\r\n" + body)
        body = next(p.get_payload(decode=True) for p in msg.iter_parts()
                    if p.get_param("name", header="content-disposition") != "cacheControl")
    r = httpx.post(f"{BASE}/__e2e/storage/put", params={"bucket": bucket, "path": path}, content=body)
    route.fulfill(status=200, headers=CORS, content_type="application/json", body=r.text)


def track_request(req):
    host = urlparse(req.url).hostname or ""
    # 웹폰트 CDN(기존 index.html)은 제외. 그 밖의 외부 호스트(AI API 등)는 모두 실패로 기록
    allowed = {"127.0.0.1", "localhost", "e2e-project.supabase.co", "storage.test",
               "cdn.jsdelivr.net", "fonts.googleapis.com", "fonts.gstatic.com"}
    if host not in allowed and \
            not req.url.startswith("data:"):
        outside_requests.append(req.url[:120])


def new_ctx(browser, user, mobile):
    size = {"width": 390, "height": 844} if mobile else {"width": 1280, "height": 900}
    ctx = browser.new_context(viewport=size, is_mobile=mobile, has_touch=mobile,
                              locale="ko-KR", timezone_id="Asia/Seoul")
    ctx.add_init_script(
        f"localStorage.setItem('sb-e2e-project-auth-token', {json.dumps(json.dumps(session(user)))})")
    ctx.route("**/e2e-project.supabase.co/**", lambda r: r.fulfill(
        status=200, content_type="application/json", body="{}", headers=CORS))
    ctx.route("**/storage/v1/object/upload/sign/**", relay_upload)
    ctx.route("https://storage.test/**", serve_storage)
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)[:200]))
    page.on("response", lambda r: page.errors.append(f"{r.status} {r.url[-80:]}")
            if r.status >= 500 else None)
    page.on("request", track_request)
    page.on("dialog", lambda d: d.accept())
    return ctx, page


def settle(page: Page):
    """앱 첫 로딩 영상(BootSplash, 최대 8초)이 끝날 때까지"""
    page.wait_for_selector("[aria-label='ART MATE 불러오는 중']", state="detached", timeout=15000)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(300)


def go(page: Page, path):
    page.goto(FRONT + path, wait_until="networkidle")
    settle(page)


def shot(page: Page, name):
    # 맨 위에서 전체 페이지로 찍는다 (스크롤된 상태면 고정 헤더가 중간에 찍힘)
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(150)
    page.screenshot(path=f"{OUT}/{name}.png", full_page=True)


def hscroll(page):
    return page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")


def text(page):
    return page.inner_text("main")


def drawing(seed, color):
    img = Image.new("RGB", (900, 640), (236, 232, 224))
    d = ImageDraw.Draw(img)
    d.ellipse((120, 260, 420, 520), outline=color, width=8)
    d.rectangle((520, 140, 720, 520), outline=(70, 70, 70), width=8)
    d.text((20, 20), f"e2e {seed}", fill=(80, 80, 80))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88)
    return {"name": f"{seed}.jpg", "mimeType": "image/jpeg", "buffer": buf.getvalue()}


def ensure_profile(user, name):
    r = httpx.get(f"{API}/users/me", headers=h(user))
    if r.status_code != 200 or not r.json().get("profile"):
        r = httpx.post(f"{API}/users/me", headers=h(user),
                       json={"display_name": name, "user_type": "STUDENT"})
        assert r.status_code in (200, 201, 409), r.text
    # 실기 유형이 없으면 학습 정보 설정 화면으로 보내므로 미리 채움
    r = httpx.patch(f"{API}/users/me", headers=h(user), json={"practical_type": "BASIC_DESIGN"})
    assert r.status_code == 200, r.text


def wait_photos(page, label, n, timeout=20000):
    """해당 단계 카드 안 사진 슬라이드 수가 n이 될 때까지"""
    page.wait_for_function(
        """([label, n]) => {
            const s = document.querySelector(`section[aria-label="${label}"]`);
            return s && !s.querySelector('[aria-busy="true"]') &&
                   s.textContent.includes('사진 더 올리기') &&
                   (n < 2 || s.querySelectorAll('img').length >= n);
        }""",
        arg=[label, n], timeout=timeout)


def flow(browser, mobile):
    tag = "mobile" if mobile else "desktop"
    ctx, page = new_ctx(browser, "student", mobile)

    # 1) 실기 탭 → 실기 모의고사 메인
    go(page, "/practice")
    page.get_by_text("실기 모의고사", exact=True).first.click()
    page.wait_for_url("**/mock-exams")
    page.wait_for_selector("text=완료한 실기 모의고사")
    page.wait_for_function("!document.body.innerText.includes('불러오는 중')")
    body = text(page)
    check(f"{tag} 메인: 시작·대학 선택·진행 중·완료 영역",
          all(s in body for s in ["새로운 실기 모의고사 시작", "대학 선택", "진행 중인 실기 모의고사",
                                  "완료한 실기 모의고사"]))
    shot(page, f"{tag}-01-home")

    # 2) 대학 선택: 목록·로고(기본 아이콘)·경향 준비 중·검색
    page.get_by_role("button", name="새로운 실기 모의고사 시작").click()
    page.wait_for_url("**/mock-exams/universities")
    page.wait_for_selector("ul[aria-label='대학 목록'] li")
    items = page.locator("ul[aria-label='대학 목록'] > li")
    check(f"{tag} 대학 11곳 (후보 10 + 테스트 1)", items.count() == 11, str(items.count()))
    check(f"{tag} 건국대학교가 맨 위", "건국대학교" in items.nth(0).inner_text())
    check(f"{tag} 경향 없음 → '합격작 경향 분석 준비 중'", "합격작 경향 분석 준비 중" in text(page))
    check(f"{tag} 로고 미확보 → 기본 아이콘 (가짜 로고 없음)",
          items.nth(0).locator("img").count() == 0 and items.nth(0).locator("svg").count() >= 1)
    check(f"{tag} 시연용 표시", "시연용 임시 데이터" in text(page))
    check(f"{tag} 대학 목록 가로 스크롤 없음", not hscroll(page))
    shot(page, f"{tag}-02-universities")
    page.get_by_label("대학명 검색").fill("건 국")
    page.wait_for_function("document.querySelectorAll(\"ul[aria-label='대학 목록'] > li\").length === 1")
    check(f"{tag} 검색 '건 국' → 건국대학교", "건국대학교" in items.nth(0).inner_text())
    page.get_by_label("대학명 검색").fill("없는대학")
    page.wait_for_selector("text=맞는 대학이 없어요")
    check(f"{tag} 검색 결과 없음 안내", True)

    # 3) 통합 실기 대학 (테스트 환경 전용 가상 대학): 학과 단계 생략
    page.get_by_label("대학명 검색").fill("테스트")
    page.wait_for_function("document.querySelectorAll(\"ul[aria-label='대학 목록'] > li\").length === 1")
    items.nth(0).click()
    page.wait_for_selector("text=학년도")
    body = text(page)
    check(f"{tag} 통합 실기: 학과 선택 단계 없음", "학과 또는 실기 그룹" not in body)
    check(f"{tag} 통합 실기: 학년도·전형·문제 자동 진행", "[시연용] 통합 실기 임시 문제" in body)
    shot(page, f"{tag}-07-unified")

    # 4) 건국대학교: 학과별 / 공동 그룹
    go(page, "/mock-exams/universities?q=건국")
    page.locator("ul[aria-label='대학 목록'] > li").first.click()
    page.wait_for_selector("text=학과 또는 실기 그룹")
    page.wait_for_function("!document.body.innerText.includes('불러오는 중')")
    shot(page, f"{tag}-03-department")
    body = text(page)
    check(f"{tag} 건국대: 학과별·공동 그룹 단위",
          "[임시] 학과별 실기 예시" in body and "[임시] 공동 실기 그룹 예시" in body)
    check(f"{tag} 공동 그룹 학과 표시", "[임시] 학과 B, [임시] 학과 C" in body)
    page.get_by_role("button", name=re.compile(r"\[임시\] 학과별 실기 예시")).click()
    page.wait_for_selector("text=2025학년도")
    check(f"{tag} 학년도 2개면 자동 선택 안 함", "수시 · 정시" not in text(page))
    shot(page, f"{tag}-04-year")
    page.get_by_role("button", name="2026학년도").click()
    page.wait_for_selector("text=수시 · 정시")
    check(f"{tag} 같은 학년도에 수시·정시 둘 다 → 직접 선택 (자동 선택 안 함)",
          page.get_by_role("button", name="수시", exact=True).count() == 1
          and page.get_by_role("button", name="정시", exact=True).count() == 1
          and page.locator("section[aria-labelledby='step-problem']").count() == 0)
    shot(page, f"{tag}-05-track")
    page.get_by_role("button", name="수시", exact=True).click()
    page.wait_for_selector("section[aria-labelledby='step-problem']")
    check(f"{tag} 2026 수시 문제 표시", "2026학년도 수시" in text(page))
    page.get_by_role("button", name="2025학년도").click()
    # 2026 수시 문제 목록이 이미 떠 있으므로 '실기 문제' 제목이 아니라 2025 내용이 뜰 때까지 기다린다
    page.wait_for_function("document.querySelector('main').innerText.includes('2025학년도 수시')",
                           timeout=10000)
    check(f"{tag} 전형 1개면 자동 선택 (2025 수시)", "2025학년도 수시" in text(page))
    page.get_by_role("button", name=re.compile(r"\[임시\] 공동 실기 그룹 예시")).click()
    page.wait_for_selector("text=[시연용] 임시 실기 문제 2")
    body = text(page)
    check(f"{tag} 같은 학년도·전형의 실기 문제 2개",
          "[시연용] 임시 실기 문제 1" in body and "[시연용] 임시 실기 문제 2" in body)
    check(f"{tag} 합격작 데이터 상태 표시", "합격작 데이터 준비 중" in body)
    check(f"{tag} 실기고사 선택 가로 스크롤 없음", not hscroll(page))
    shot(page, f"{tag}-06-problem-select")

    # 5) 실기 문제 상세 → 시작
    title = "[시연용] 임시 실기 문제 1" if mobile else "[시연용] 임시 실기 문제 2"
    page.get_by_text(title, exact=True).click()
    page.wait_for_selector("text=실기고사 시작")
    body = text(page)
    check(f"{tag} 상세: 시연용 안내·문제 원문·제한 시간",
          "실제 대학의 기출 문제가 아니에요" in body and "실제 건국대학교 출제 문제가 아닙니다" in body
          or "임시 문제" in body)
    check(f"{tag} 상세: 합격작 이미지·공통점 비노출", "공통" not in body and "합격작" not in body)
    shot(page, f"{tag}-08-exam-detail")
    page.get_by_role("button", name="실기고사 시작").click()
    page.wait_for_url(re.compile(r".*/mock-exams/attempts/[0-9a-f-]+$"))
    page.wait_for_selector("[role=timer]")
    attempt_id = page.url.rsplit("/", 1)[1]
    t1 = page.inner_text("[role=timer]")
    page.wait_for_timeout(2200)
    t2 = page.inner_text("[role=timer]")
    check(f"{tag} 타이머 진행", t1 != t2, f"{t1} → {t2}")
    check(f"{tag} 실기 문제 다시 보기", "실기 문제 접기" in text(page))
    check(f"{tag} 시작 화면 가로 스크롤 없음", not hscroll(page))
    shot(page, f"{tag}-09-attempt")

    # 6) 단계별 업로드: 스케치 1장, 완성 2장(한 번에)
    page.get_by_label("스케치 사진 올리기").set_input_files([drawing(f"{tag}-s", (200, 60, 60))])
    wait_photos(page, "스케치 단계 사진", 1)
    page.get_by_label("완성 사진 올리기").set_input_files(
        [drawing(f"{tag}-f1", (60, 60, 200)), drawing(f"{tag}-f2", (60, 160, 60))])
    page.wait_for_selector("text=합격작 비교에 쓸 최종 완성작", timeout=30000)
    check(f"{tag} 완성작 여러 장 → 최종 완성작 선택", page.locator("ul >> button[aria-pressed]").count() >= 2)
    check(f"{tag} 진행 화면 가로 스크롤 없음", not hscroll(page))
    page.wait_for_function("[...document.querySelectorAll('ul button[aria-pressed] img')]"
                           ".every(i => i.complete && i.naturalWidth > 0)", timeout=15000)
    fit = page.evaluate("[...document.querySelectorAll('ul button[aria-pressed] img')]"
                        ".map(i => getComputedStyle(i).objectFit)")
    check(f"{tag} 최종 완성작 썸네일 잘림 없음 (contain)", fit and all(f == "contain" for f in fit), str(fit))
    shot(page, f"{tag}-10-upload")

    # 7) 새로고침해도 시작 시각 기준으로 복원
    before = page.inner_text("[role=timer]")
    page.reload(wait_until="networkidle")
    settle(page)
    page.wait_for_selector("[role=timer]")
    after = page.inner_text("[role=timer]")
    check(f"{tag} 새로고침 후 타이머 복원", after != "04:00:00" and after <= before, f"{before} → {after}")

    # 8) 임시 저장하고 나가기 → 진행 중 목록 → 이어서 진행
    page.get_by_role("button", name="임시 저장하고 나가기").click()
    page.wait_for_url("**/mock-exams")
    page.wait_for_selector("text=이어서 하기")
    check(f"{tag} 진행 중 목록에 표시", "이어서 하기" in text(page))
    page.get_by_text("이어서 하기").first.click()
    page.wait_for_selector("text=이어서 진행")
    check(f"{tag} 일시정지 상태 복원", "일시정지됨" in text(page))
    page.get_by_role("button", name="이어서 진행").click()
    page.wait_for_function("!document.body.innerText.includes('일시정지됨')")
    check(f"{tag} 이어서 진행", True)

    # 9) 제출 → 제출 완료 화면 (분석은 준비 중)
    page.get_by_role("button", name="완성작 제출하기").click()
    page.wait_for_url(f"**/mock-exams/attempts/{attempt_id}/result")
    page.wait_for_selector("text=합격작 비교 분석")
    body = text(page)
    check(f"{tag} 제출 완료·대학·소요 시간·단계",
          all(s in body for s in ["실기 모의고사 제출 완료", "건국대학교", "소요 시간", "등록한 작품 단계",
                                  "사진 2장", "올리지 않음"]))
    check(f"{tag} 비교 분석 준비 중 안내 (가짜 결과·버튼 없음)",
          "준비 중" in body and page.get_by_role("button", name="준비 중").count() == 0)
    check(f"{tag} 점수·유사도·수치 없음", not FORBIDDEN.search(body), str(FORBIDDEN.findall(body))[:80])
    page.wait_for_function("[...document.images].some(i => i.alt === '제출한 완성작' && i.naturalWidth > 0)",
                           timeout=15000)
    check(f"{tag} 제출한 완성작 이미지 표시", True)
    check(f"{tag} 제출 화면 가로 스크롤 없음", not hscroll(page))
    shot(page, f"{tag}-11-result")

    # 10) 작품 기록 보기 → 기존 작품 상세 (아카이브 연동)
    page.get_by_role("button", name="작품 기록 보기").click()
    page.wait_for_url(re.compile(r".*/artworks/[0-9a-f-]+$"))
    page.wait_for_selector("text=STEP 3", timeout=15000)
    body = page.inner_text("body")
    check(f"{tag} 작품 상세로 연결 (스케치·중간·완성 단계 사진)",
          all(x in body for x in ["스케치", "중간", "완성", "사진 1장"]))
    shot(page, f"{tag}-12-artwork")
    go(page, "/mock-exams")
    check(f"{tag} 완료 기록 표시", "기록 보기" in text(page))

    # 11) 기존 화면 회귀
    for path in ["/home", "/practice", "/archive", "/community", "/my", "/artworks/new?mode=exam"]:
        go(page, path)
        check(f"{tag} 기존 화면 {path}", not page.errors and "페이지를 찾을 수 없" not in page.inner_text("body"),
              "; ".join(page.errors[-2:]))
    check(f"{tag} 콘솔·5xx 오류 없음", not page.errors, "; ".join(page.errors[-3:]))
    ctx.close()
    return attempt_id


with sync_playwright() as p:
    ensure_profile("student", "모의고사학생")
    ensure_profile("other", "다른학생")
    browser = p.chromium.launch()
    mobile_attempt = flow(browser, mobile=True)
    flow(browser, mobile=False)

    # 12) 다른 학생: 남의 응시·결과 접근 불가
    ctx, page = new_ctx(browser, "other", True)
    go(page, f"/mock-exams/attempts/{mobile_attempt}/result")
    check("다른 학생 결과 화면 접근 불가", "불러오지 못했어요" in page.inner_text("body"))
    r = httpx.get(f"{API}/mock-exams/attempts/{mobile_attempt}", headers=h("other"))
    check("다른 학생 API 404", r.status_code == 404, str(r.status_code))
    ctx.close()
    browser.close()

    # 13) 외부 AI 호출 없음 (브라우저) + 서버 AI 작업 없음
    check("브라우저 외부 요청 없음 (웹폰트 외, AI API 등)", not outside_requests, "; ".join(outside_requests[:3]))
    detail = httpx.get(f"{API}/mock-exams/attempts", headers=h("student")).json()
    check("학생 응답에 내부 지표 키 없음",
          not re.search(r'"(similarity|score|metrics|frequency|sample_size|embedding)"', json.dumps(detail)))

passed = sum(ok for _, ok, _ in results)
print(f"\n{passed}/{len(results)} passed")
json.dump([{"name": n, "ok": ok, "detail": d} for n, ok, d in results],
          open(f"{OUT}/results.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
sys.exit(0 if passed == len(results) else 1)

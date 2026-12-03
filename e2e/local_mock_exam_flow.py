"""v1.5 실기 모의고사 로컬 전체 스택 E2E (실제 API + 로컬 PostgreSQL + 실제 브라우저).

흐름: 9개 대학(가나다순·시연용 경향·준비 중 대학) → 건국대 → 학년도 → 학과 카드 안 [수시](정시 준비 중) →
문제 상세(학년도별 문제·주제물 3장·확대, 글로컬 출처) → 시작(진행 중 문제·주제물 확대, 타이머 유지) → 업로드 → 제출 → 동의 → 합격작 비교 분석 →
결과(세 영역, 수치 없음) → 새로고침 유지 → 아카이브 연결 → 기존 화면 회귀 → 다른 학생 차단.
Worker는 /__e2e/drain. 서버가 FakeVision이면 가짜 분석, E2E_REAL_AI=1이면 실제 OpenAI (v1.6).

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


NINE = ["건국대학교", "경희대학교", "국민대학교", "단국대학교(죽전)", "서울과학기술대학교",
        "서울대학교", "숙명여자대학교", "이화여자대학교", "중앙대학교"]
GROUP = ["산업디자인학과", "실내디자인학과", "패션디자인학과", "조형예술학과"]
# 학년도별 실기 문제 (재현 자료) — 서로 뒤바뀌지 않았는지 확인
PROBLEMS = {
    2025: {"prompt": "제시된 이미지를 활용하여 비대칭과 확장을 표현하시오.",
           "names": ["락킹플라이어", "당근", "삽"],
           "files": ["2025/locking-pliers.webp", "2025/carrot.webp", "2025/shovel.webp"],
           "notice": "실제 출제된 이미지와 다를 수 있습니다."},
    2024: {"prompt": "제시된 이미지를 활용하여 회전과 확산을 표현하시오.",
           "names": ["참외", "손톱깎이", "투명 디스펜서"],
           "files": ["2024/oriental-melon.webp", "2024/nail-clipper.webp", "2024/transparent-dispenser.webp"],
           "notice": "실제 제공된 이미지와 차이가 있을 수 있습니다."},
}
# 실제 분석 시연용 '학생 작품 자리' 이미지 (학년도별). 실제 학생 작품이 아니라, 응시한 실기고사의 기준에
# 들어 있지 않은 다른 학년도 합격작을 쓴다 (예: 2024 응시 → 2025 합격작). 없으면 그린 그림
STUDENT_IMAGES = {y: os.environ.get(f"E2E_STUDENT_IMAGE_{y}") for y in (2024, 2025)}


def student_file(tag, year):
    path = STUDENT_IMAGES.get(year)
    if path:
        return {"name": f"{tag}.png", "mimeType": "image/png", "buffer": open(path, "rb").read()}
    return drawing(f"{tag}-f1", (60, 60, 200))


def drain_until(page, timeout=240):
    """Worker 실행 (/__e2e/drain) → 화면이 결과를 보여 줄 때까지."""
    end = time.time() + timeout
    while time.time() < end:
        httpx.post(f"{BASE}/__e2e/drain", timeout=600)
        body = page.inner_text("main")
        if "합격작들의 공통적인 특징" in body or "완료하지 못했어요" in body:
            return
        page.wait_for_timeout(2000)


def flow(browser, mobile, dept, year):
    tag = "mobile" if mobile else "desktop"
    ctx, page = new_ctx(browser, "student", mobile)

    # 1) 실기 탭 → 실기 모의고사 메인 → 대학 선택
    go(page, "/practice")
    page.get_by_text("실기 모의고사", exact=True).first.click()
    page.wait_for_url("**/mock-exams")
    page.wait_for_selector("text=완료한 실기 모의고사")
    shot(page, f"{tag}-01-home")
    page.get_by_role("button", name="새로운 실기 모의고사 시작").click()
    page.wait_for_url("**/mock-exams/universities")
    page.wait_for_selector("ul[aria-label='대학 목록'] li")
    items = page.locator("ul[aria-label='대학 목록'] > li")
    names = [items.nth(i).locator("[class*='uniName']").inner_text() for i in range(items.count())]
    real = [n for n in names if "테스트" not in n]
    check(f"{tag} 대학 9개 가나다순 (테스트 환경 전용 가상 대학 제외)", real == NINE, str(real))
    body = text(page)
    check(f"{tag} 시연용 경향 8곳에 '시연용 예시' 표시", body.count("시연용 예시") >= 8, str(body.count("시연용 예시")))
    konkuk_card = items.nth(0).inner_text()
    check(f"{tag} 건국대: 실제 분석 경향 (시연용 표시 없음·근거 표시)",
          "시연용 예시" not in konkuk_card and "기준" in konkuk_card, konkuk_card[:80])
    check(f"{tag} 점수·수치 없음 (대학 선택)", not FORBIDDEN.search(body), str(FORBIDDEN.findall(body))[:60])
    check(f"{tag} 대학 목록 가로 스크롤 없음", not hscroll(page))
    shot(page, f"{tag}-02-universities")
    # 준비 중 대학: 이동하지 않고 안내만
    items.nth(1).click()
    page.wait_for_selector("text=실기고사 데이터 준비 중이에요")
    check(f"{tag} 경희대 선택 → 이동 없이 '준비 중' 안내", page.url.endswith("/mock-exams/universities"))
    shot(page, f"{tag}-03-preparing")

    # 2) 건국대 → 학년도 → 학과 → 수시·정시 → (문제 1개) 바로 상세
    items.nth(0).click()
    page.wait_for_selector("text=1. 학년도")
    check(f"{tag} 학년도 2024·2025", "2024학년도" in text(page) and "2025학년도" in text(page))
    shot(page, f"{tag}-04-year")
    page.get_by_role("button", name=f"{year}학년도").click()
    page.wait_for_selector("ul[aria-label='학과 목록'] li")
    depts = page.locator("ul[aria-label='학과 목록'] > li")
    check(f"{tag} 학과 선택지 11개", depts.count() == 11, str(depts.count()))
    disabled = page.locator("ul[aria-label='학과 목록'] > li[aria-disabled='true']").count()
    expected_disabled = 7
    check(f"{tag} 데이터 없는 학과는 '준비 중'(선택 불가)", disabled == expected_disabled, str(disabled))
    gray = "반복적으로 관찰됩니다"
    check(f"{tag} 학과 카드에 회색 설명 문구 없음 (경향 키워드만)",
          gray not in depts.nth(0).inner_text() and gray not in page.locator("ul[aria-label='학과 목록']").inner_text())
    check(f"{tag} 기존 3번 수시·정시·4번 실기 문제 영역 없음",
          "수시 · 정시" not in text(page) and "4. 실기 문제" not in text(page))
    card = depts.filter(has_text=dept).first
    early = card.get_by_role("button", name=re.compile("^수시"))
    regular = card.get_by_role("button", name=re.compile("정시"))
    check(f"{tag} 학과 카드 안 [수시 >] [정시 · 준비 중]", early.count() == 1 and regular.count() == 1)
    check(f"{tag} 정시는 준비 중 (비활성)", regular.is_disabled() and "준비 중" in regular.inner_text())
    rb, eb = regular.bounding_box(), early.bounding_box()
    check(f"{tag} 전형 버튼 가로 배치·터치 크기 44px 이상",
          abs(rb["y"] - eb["y"]) < 2 and eb["height"] >= 44 and abs(rb["width"] - eb["width"]) < 4,
          f"{eb} {rb}")
    url_before = page.url
    regular.click(force=True)
    page.wait_for_timeout(500)
    check(f"{tag} 정시를 눌러도 이동하지 않음", page.url == url_before)
    check(f"{tag} 학과·전형 화면 가로 스크롤 없음", not hscroll(page))
    shot(page, f"{tag}-05-department")
    early.click()
    page.wait_for_url(re.compile(r".*/mock-exams/exams/[0-9a-f-]+\?department=.*"))
    page.wait_for_selector("text=실기고사 시작하기")
    body = text(page)
    check(f"{tag} 수시 → 바로 문제 상세, 고른 학과 표시", dept in body)
    check(f"{tag} 상세 상단: 학년도·수시·제한 시간 4시간",
          f"{year}학년도 수시" in body and "제한 시간 4시간" in body)
    p_expect = PROBLEMS[year]
    check(f"{tag} {year} 문제 문구", p_expect["prompt"] in body, body[:200])
    figs = page.locator("ul[aria-label='주제물'] > li")
    names = [figs.nth(i).inner_text().strip() for i in range(figs.count())]
    check(f"{tag} {year} 주제물 3개·이름 순서", names == p_expect["names"], str(names))
    page.wait_for_function(
        "() => [...document.querySelectorAll(\"ul[aria-label='주제물'] img\")].every(i => i.complete && i.naturalWidth > 0)")
    srcs = page.eval_on_selector_all("ul[aria-label='주제물'] img", "els => els.map(e => e.src.split('/').slice(-2).join('/'))")
    check(f"{tag} {year} 주제물 이미지-이름 매칭", srcs == p_expect["files"], str(srcs))
    tops = page.eval_on_selector_all("ul[aria-label='주제물'] > li", "els => els.map(e => Math.round(e.getBoundingClientRect().top))")
    check(f"{tag} 주제물 3장 한 줄", len(set(tops)) == 1, str(tops))
    boxes = page.eval_on_selector_all(
        "ul[aria-label='주제물'] button", "els => els.map(e => [Math.round(e.offsetWidth), Math.round(e.offsetHeight)])")
    check(f"{tag} 주제물 칸 크기 통일 (정사각)", len({tuple(b) for b in boxes}) == 1 and boxes[0][0] == boxes[0][1], str(boxes))
    check(f"{tag} 재현 자료 안내", p_expect["notice"] in body)
    check(f"{tag} 글로컬캠퍼스 출처 안내", "글로컬캠퍼스" in body)
    check(f"{tag} 상세: 합격작 이미지 비노출", page.locator("img[alt*='합격작']").count() == 0)
    check(f"{tag} 시작 전 타이머 없음", page.locator("[role=timer]").count() == 0)
    shot(page, f"{tag}-07-exam-detail")
    figs.nth(1).get_by_role("button").click()
    page.wait_for_selector("[role=dialog]")
    check(f"{tag} 주제물 확대: 이름 표시", p_expect["names"][1] in page.locator("[role=dialog]").inner_text())
    shot(page, f"{tag}-07b-zoom")
    page.keyboard.press("Escape")

    # 3) 시작 → 업로드 → 제출
    page.get_by_role("button", name="실기고사 시작하기").click()
    page.wait_for_url(re.compile(r".*/mock-exams/attempts/[0-9a-f-]+$"))
    page.wait_for_selector("[role=timer]")
    attempt_id = page.url.rsplit("/", 1)[1]
    check(f"{tag} 진행 화면에 고른 학과", dept in text(page))
    body = text(page)
    check(f"{tag} 진행 중 문제 문구·주제물 이름", p_expect["prompt"] in body and all(n in body for n in p_expect["names"]))
    page.locator("ul[aria-label='주제물'] > li").nth(2).get_by_role("button").click()
    page.wait_for_selector("[role=dialog]")
    t1 = page.locator("[role=timer]").inner_text()
    page.wait_for_timeout(2200)
    check(f"{tag} 진행 중 확대: 이름 표시", p_expect["names"][2] in page.locator("[role=dialog]").inner_text())
    shot(page, f"{tag}-08b-attempt-zoom")
    page.keyboard.press("Escape")
    t2 = page.locator("[role=timer]").inner_text()
    check(f"{tag} 확대 중에도 타이머 계속 (초기화·종료 없음)", t1 != t2 and "/result" not in page.url, f"{t1} → {t2}")
    shot(page, f"{tag}-08-attempt")
    page.get_by_label("완성 사진 올리기").set_input_files([student_file(f"{tag}-final", year)])
    wait_photos(page, "완성 단계 사진", 1, timeout=30000)
    check(f"{tag} 진행 화면 가로 스크롤 없음", not hscroll(page))
    shot(page, f"{tag}-09-upload")
    page.get_by_role("button", name="완성작 제출하기").click()
    page.wait_for_url(f"**/mock-exams/attempts/{attempt_id}/result")
    page.wait_for_selector("text=합격작 비교 분석")

    # 4) 동의 → 분석 요청 → 진행 상태 → 결과
    page.wait_for_function(
        "['동의하고 분석 받기', '합격작 비교 분석 받기'].some(t => document.body.innerText.includes(t))")
    if page.get_by_role("link", name="동의하고 분석 받기").count():
        check(f"{tag} 동의 전: 동의 안내 (외부 전송 전)", "OpenAI" in text(page))
        page.get_by_role("link", name="동의하고 분석 받기").click()
        page.wait_for_url("**/ai-consent?purpose=MOCK_EXAM_COMPARISON")
        page.wait_for_selector("text=OpenAI, L.L.C.")
        shot(page, f"{tag}-10a-consent")
        page.get_by_label("태어난 해").select_option("2000")
        page.get_by_label("태어난 달").select_option("01")
        page.get_by_text("AI(OpenAI)로 보내는 데 동의합니다").click()
        page.get_by_role("button", name="동의하기").click()
        page.wait_for_url(f"**/mock-exams/attempts/{attempt_id}/result")
    page.get_by_role("button", name="합격작 비교 분석 받기").click()
    page.wait_for_selector("text=합격작과 비교하고 있어요")
    check(f"{tag} 분석 중 진행 상태 표시", True)
    shot(page, f"{tag}-10-analyzing")
    started = time.time()
    drain_until(page)
    elapsed = round(time.time() - started, 1)
    page.wait_for_selector("text=합격작들의 공통적인 특징", timeout=30000)
    body = text(page)
    check(f"{tag} 결과: 세 영역 (공통 특징·공통점·차이점 및 개선 방향)",
          all(s in body for s in ["합격작들의 공통적인 특징", "내 작품과의 공통점", "내 작품과의 차이점 및 개선 방향"]),
          f"{elapsed}s")
    check(f"{tag} 결과: 대학·학과·학년도", "건국대학교" in body and dept in body and f"{year}학년도" in body)
    analysis_text = body.split("합격작 비교 분석", 1)[1]
    check(f"{tag} 결과에 점수·수치·그래프 없음", not FORBIDDEN.search(analysis_text)
          and page.locator("main canvas, main svg[role='img']").count() == 0,
          str(FORBIDDEN.findall(analysis_text))[:80])
    check(f"{tag} 비교 기준·글로컬 출처 안내", "같은 실기고사" in body and "글로컬캠퍼스" in body)
    check(f"{tag} 결과 화면 가로 스크롤 없음", not hscroll(page))
    shot(page, f"{tag}-11-result")
    page.reload(wait_until="networkidle")
    settle(page)
    page.wait_for_selector("text=합격작들의 공통적인 특징")
    check(f"{tag} 새로고침 후에도 결과 유지", True)

    # 5) 아카이브(작품 상세)에서 결과로 연결
    page.get_by_role("button", name="작품 기록 보기").click()
    page.wait_for_url(re.compile(r".*/artworks/[0-9a-f-]+$"))
    page.wait_for_selector("text=실기 모의고사", timeout=15000)
    card = page.get_by_role("link", name=re.compile("실기 모의고사"))
    check(f"{tag} 아카이브 작품 상세 → 비교 분석 결과 카드", "결과가 있어요" in card.inner_text())
    shot(page, f"{tag}-12-archive")
    card.click()
    page.wait_for_selector("text=합격작들의 공통적인 특징")
    check(f"{tag} 아카이브에서 결과 다시 보기", True)

    # 6) 기존 화면 회귀
    for path in ["/home", "/practice", "/archive", "/community", "/my"]:
        go(page, path)
        check(f"{tag} 기존 화면 {path}", "페이지를 찾을 수 없" not in page.inner_text("body"))
    check(f"{tag} 콘솔·5xx 오류 없음", not page.errors, "; ".join(page.errors[-3:]))
    ctx.close()
    return attempt_id, elapsed


with sync_playwright() as p:
    ensure_profile("student", "모의고사학생")
    ensure_profile("other", "다른학생")
    browser = p.chromium.launch()
    mobile_attempt, t_mobile = flow(browser, mobile=True, dept="실내디자인학과", year=2024)
    _, t_desktop = flow(browser, mobile=False, dept="조형예술학과", year=2025)

    # 7) 네 학과 → 같은 실기고사 ID, 학년도별로 다름
    sel_uni = httpx.get(f"{API}/mock-exams/universities?q=건국", headers=h("student")).json()[0]
    sel = httpx.get(f"{API}/mock-exams/universities/{sel_uni['id']}/selection", headers=h("student")).json()
    ids = {d["name"]: d["id"] for d in sel["departments"]}
    for y in (2024, 2025):
        exams = {o["exams"][0]["id"] for o in sel["offerings"]
                 if o["admission_year"] == y and o["department_id"] in {ids[n] for n in GROUP}}
        check(f"{y} 네 학과 → 같은 실기고사 1개", len(exams) == 1)

    # 8) 다른 학생: 남의 응시·결과 접근 불가
    ctx, page = new_ctx(browser, "other", True)
    go(page, f"/mock-exams/attempts/{mobile_attempt}/result")
    check("다른 학생 결과 화면 접근 불가", "불러오지 못했어요" in page.inner_text("body"))
    r = httpx.get(f"{API}/mock-exams/attempts/{mobile_attempt}", headers=h("other"))
    check("다른 학생 API 404", r.status_code == 404, str(r.status_code))
    ctx.close()
    browser.close()

    # 9) 브라우저는 외부 AI를 직접 부르지 않음 (분석은 서버 Worker)
    check("브라우저 외부 요청 없음 (웹폰트 외)", not outside_requests, "; ".join(outside_requests[:3]))
    detail = httpx.get(f"{API}/mock-exams/attempts/{mobile_attempt}", headers=h("student")).json()
    check("학생 응답에 내부 지표 키 없음",
          not re.search(r'"(similarity|score|metrics|frequency|sample_size|embedding|ratio|observed_ids)"',
                        json.dumps(detail)))

passed = sum(ok for _, ok, _ in results)
print(f"\n{passed}/{len(results)} passed  (분석 대기: 모바일 {t_mobile}s, 데스크톱 {t_desktop}s)")
json.dump([{"name": n, "ok": ok, "detail": d} for n, ok, d in results],
          open(f"{OUT}/results.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
sys.exit(0 if passed == len(results) else 1)

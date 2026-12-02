"""ART MATE v1.1 운영 쓰기 E2E: 원본 제시물 사진·시험 조건·표현 의도·비교 화면·사용자 간 차단.

!! 운영 DB·Storage에 실제로 기록한다. --confirm-write 없이는 아무것도 하지 않고 계획만 출력한다. !!

계정 (환경변수만, 출력하지 않음):
  ARTMATE_STUDENT_EMAIL / ARTMATE_STUDENT_PASSWORD   테스트 학생 A (작품 소유자)
  ARTMATE_OTHER_EMAIL   / ARTMATE_OTHER_PASSWORD     테스트 학생 B (접근 차단 확인용, 쓰기 없음)

운영에 남는 것: 작품 1개(소프트 삭제, deleted_at), 단계 행, 사진 행(status=DELETED).
Storage 파일은 끝에 작품 삭제 → 서버 정리로 지운다. 결과에 정리 확인 항목이 있다.

  python -X utf8 e2e/prod_reference_flow.py --out <저장소 밖 폴더>                  # 계획만 (기본)
  python -X utf8 e2e/prod_reference_flow.py --confirm-write --out <저장소 밖 폴더>  # 실제 실행
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import struct
import sys
import zlib
from pathlib import Path

from playwright.sync_api import APIRequestContext, Browser, sync_playwright

FRONT = os.environ.get("ARTMATE_FRONT_URL", "https://art-mate-two.vercel.app")
API = os.environ.get("ARTMATE_API_URL", "https://art-mate-dwc9.onrender.com") + "/api/v1"
MOBILE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 900}
ARTWORK_URL = re.compile(r".*/artworks/[0-9a-f-]{36}$")
TITLE_PREFIX = "[E2E] v1.1 원본 점검"

PLAN = """실행 순서 (--confirm-write 필요)
 0. 사전: /health/db = ok·0016, A의 기존 '[E2E] v1.1' 작품 없음, B 로그인 가능
 1. A 모바일 등록 화면: GIF 형식 안내(서버 호출 없음) → 원본 2장 선택 → 시험 조건·표현 의도 입력 → 작품 생성
 2. API 확인: 시험 조건·표현 방식 순서·의도 저장, 원본 2장, 작품 사진(photo_count) 0
 3. API로 단계 사진 1장 업로드 → 모바일 상세: 원본↔내 작품 나란히, 조건·의도 표시, 가로 스크롤 없음
 4. 수정 화면: 원본 1 교체(같은 자리) → 원본 2 삭제 → 사진 추가 → 의도 수정 저장
 5. API로 5장까지 채운 뒤 6번째 요청이 거절되는지 (최대 5장)
 6. comparison-input 준비 상태, 데스크톱 상세 나란히
 7. B: A 작품의 상세·원본 목록·비교 입력·업로드 요청·삭제 → 모두 404, A 원본 파일 Storage 직접 읽기·서명 → 거절
    (대조: A 본인 Storage 읽기는 성공)
 8. 정리(항상): 이번 실행의 고유 제목 + 실행 전에 없던 ID만 삭제 → API 404, 원본 Storage 파일 삭제
 9. 보존: A 기존 작품·B 작품 목록 응답이 실행 전 스냅샷과 완전히 같은지
"""

results: list[dict] = []


def record(area: str, check: str, ok: bool | None, detail: str = "") -> None:
    status = "PASS" if ok else ("SKIP" if ok is None else "FAIL")
    results.append({"area": area, "check": check, "status": status, "detail": detail})
    print(f"[{status}] {area} · {check} {('- ' + detail) if detail else ''}", flush=True)


def make_png(rgb: tuple[int, int, int], size: int = 120) -> bytes:
    """단색 PNG. 색이 다르면 sha256이 달라 서버 중복 검사에 걸리지 않는다."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    row = b"\x00" + bytes(rgb) * size
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(row * size))
        + chunk(b"IEND", b"")
    )


def png_file(name: str, rgb: tuple[int, int, int]) -> dict:
    return {"name": name, "mimeType": "image/png", "buffer": make_png(rgb)}


class Session:
    """브라우저 로그인 1회 → 토큰, Supabase URL·공개 anon 키(로그인 요청 헤더에서) 확보. 값은 출력하지 않는다."""

    def __init__(self, pw, browser: Browser, email: str, password: str, viewport: dict):
        self.ctx = browser.new_context(
            viewport=viewport,
            is_mobile=viewport is MOBILE,
            locale="ko-KR",
            timezone_id="Asia/Seoul",
        )
        self.page = self.ctx.new_page()
        self.page.on("dialog", lambda d: d.accept())
        self.errors: list[str] = []
        self.page.on("pageerror", lambda e: self.errors.append("PAGEERROR " + str(e)[:160]))
        self.page.on(
            "response",
            lambda r: (
                self.errors.append(f"{r.status} {r.url.split('?')[0][-80:]}")
                if r.status >= 500
                else None
            ),
        )
        self.apikey = self.supabase = None

        def grab(req):
            if "/auth/v1/token" in req.url and self.apikey is None:
                self.apikey = req.headers.get("apikey")
                self.supabase = req.url.split("/auth/v1/")[0]

        self.page.on("request", grab)
        self.page.goto(f"{FRONT}/login", wait_until="networkidle")
        self.page.locator("input[type=email]").fill(email)
        self.page.locator("input[type=password]").fill(password)
        self.page.locator("button[type=submit]").first.click()
        self.page.wait_for_url(lambda u: "/login" not in u, timeout=30000)
        self.page.wait_for_load_state("networkidle")
        self.token = self.page.evaluate(
            """() => { for (const k of Object.keys(localStorage)) if (/^sb-.*-auth-token$/.test(k)) {
                 try { return JSON.parse(localStorage.getItem(k)).access_token } catch (e) {} } return null }"""
        )
        self.api: APIRequestContext = pw.request.new_context(
            extra_http_headers={"Authorization": f"Bearer {self.token}"}, timeout=90000
        )

    def storage(self, method: str, path: str, bearer: str | None) -> int:
        """Supabase Storage 직접 호출 (RLS 확인용). bearer=None이면 anon."""
        headers = {"apikey": self.apikey or "", "Authorization": f"Bearer {bearer or self.apikey}"}
        url = f"{self.supabase}/storage/v1/object/{path}"
        res = (
            self.api.get(url, headers=headers)
            if method == "GET"
            else self.api.post(url, headers=headers, data={"expiresIn": 60})
        )
        return res.status

    def go(self, path: str) -> None:
        self.page.goto(FRONT + path, wait_until="networkidle", timeout=60000)
        self.page.wait_for_timeout(1200)

    def hscroll(self) -> bool:
        return self.page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")

    def close(self) -> None:
        self.api.dispose()
        self.ctx.close()


def snapshot(s: Session) -> dict[str, str]:
    """본인 작품 전체 {id: 목록 응답 JSON}. 실행 전후 비교로 기존 작품이 바뀌지 않았는지 확인한다."""
    items, offset = {}, 0
    while True:
        res = s.api.get(f"{API}/artworks?limit=100&offset={offset}")
        if res.status != 200:
            raise RuntimeError(f"작품 목록 조회 실패 HTTP {res.status}")
        page = res.json()["items"]
        items.update({x["id"]: json.dumps(x, sort_keys=True, ensure_ascii=False) for x in page})
        offset += len(page)
        if not page or offset >= res.json()["total"]:
            return items


def is_test_artwork(s: Session, aid: str, title: str, existing: dict[str, str]) -> bool:
    """삭제·수정 대상이 이번 실행에서 만든 테스트 작품인지 엄격히 확인.

    - UUID 형식, 실행 전 스냅샷에 없던 ID (기존 작품이면 거부)
    - 이 계정(A) 토큰으로 조회 가능 = A 소유
    - 제목이 이번 실행의 고유 제목(타임스탬프 포함)과 정확히 일치
    """
    if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", aid or ""):
        return False
    if aid in existing:
        return False
    res = s.api.get(f"{API}/artworks/{aid}")
    return res.status == 200 and res.json().get("title") == title


def refs(s: Session, aid: str) -> list[dict]:
    res = s.api.get(f"{API}/artworks/{aid}/reference-photos")
    return res.json()["items"] if res.status == 200 else []


def api_upload(
    s: Session, aid: str, kind: str, rgb: tuple[int, int, int], **extra
) -> tuple[int, dict | None]:
    """API 업로드 요청 → Storage PUT(서명 URL) → 완료. kind: reference | stage. (상태코드, 티켓)"""
    data = make_png(rgb)
    url = (
        f"{API}/artworks/{aid}/reference-photos"
        if kind == "reference"
        else f"{API}/artworks/{aid}/photos"
    )
    body = {"content_type": "image/png", "file_size": len(data), "file_name": "e2e.png", **extra}
    res = s.api.post(url, data=body)
    if res.status != 201:
        return res.status, None
    ticket = res.json()
    put = s.api.put(
        ticket["upload"]["url"],
        data=data,
        headers={"Content-Type": "image/png", "x-upsert": "false"},
    )
    if put.status not in (200, 201):
        return put.status, ticket
    done = s.api.post(f"{url}/{ticket['photo']['id']}/complete")
    return done.status, ticket


def create_flow(a: Session, stamp: str) -> str:
    a.go("/artworks/new")
    a.page.get_by_label("작품명").fill(f"{TITLE_PREFIX} {stamp}")
    a.page.get_by_label("주제 또는 소재 (선택)").fill("유리컵과 사과 (자동 점검, 삭제 예정)")
    files = a.page.locator("input[type=file][multiple]")
    files.set_input_files(
        [{"name": "anim.gif", "mimeType": "image/gif", "buffer": b"GIF89a" + b"0" * 40}]
    )
    record(
        "등록",
        "잘못된 형식 즉시 안내",
        a.page.get_by_text("JPG, PNG, WEBP 사진만").first.is_visible(),
    )
    files.set_input_files(
        [png_file("ref1.png", (40, 160, 70)), png_file("ref2.png", (30, 40, 120))]
    )
    record(
        "등록", "원본 미리보기 2장", a.page.get_by_role("img", name="올릴 원본 사진").count() == 2
    )
    a.page.locator("summary", has_text="시험 조건").click()
    a.page.get_by_label("화지 규격").fill("4절")
    a.page.get_by_label("추가 시험 조건").fill("제시물 2개 이상 사용")
    a.page.get_by_label("시험 시간 (분)").fill("240")
    a.page.locator("summary", has_text="표현 의도").click()
    a.page.get_by_role("button", name="회전·기울이기").click()
    a.page.get_by_role("button", name="확대·축소").click()
    a.page.get_by_label("의도 설명").fill("유리컵을 기울여 역동적인 구도를 만들었다. (E2E)")
    record("등록", "모바일 가로 스크롤 없음", not a.hscroll())
    a.page.get_by_role("button", name="작품 기록 시작하기").click()
    a.page.wait_for_url(ARTWORK_URL, timeout=60000)
    return a.page.url.rsplit("/", 1)[1]


def run(pw, browser: Browser, creds: dict, out: Path) -> None:
    health = pw.request.new_context().get(f"{API}/health/db").json()
    record(
        "사전",
        "/health/db ok·0016",
        health.get("schema_status") == "ok" and health.get("db_revision") == "0016",
        f"{health.get('schema_status')} db={health.get('db_revision')} code={health.get('code_revision')}",
    )
    if health.get("schema_status") != "ok":
        return
    a = Session(pw, browser, creds["a_email"], creds["a_pw"], MOBILE)
    b = Session(pw, browser, creds["b_email"], creds["b_pw"], DESKTOP)
    record("사전", "A·B 로그인", bool(a.token and b.token and a.apikey))
    if not (a.token and b.token and a.apikey):
        return
    me_a, me_b = a.api.get(f"{API}/users/me").json(), b.api.get(f"{API}/users/me").json()
    record(
        "사전",
        "A·B는 서로 다른 학생",
        me_a["id"] != me_b["id"] and me_a.get("user_type") == me_b.get("user_type") == "STUDENT",
    )
    pre_a, pre_b = snapshot(a), snapshot(b)
    record(
        "사전", "실행 전 스냅샷", True, f"A 기존 작품 {len(pre_a)}개 · B {len(pre_b)}개 (변경 금지)"
    )
    left = [x for x in pre_a.values() if json.loads(x)["title"].startswith(TITLE_PREFIX)]
    record("사전", "이전 E2E 작품 없음", not left, f"{len(left)}개 남아 있음" if left else "")
    if left or me_a["id"] == me_b["id"]:
        return

    stamp = dt.datetime.now().strftime("%m%d-%H%M%S")
    title = f"{TITLE_PREFIX} {stamp}"
    aid = None
    ref_path = None
    try:
        # 1~2) 등록 흐름
        aid = create_flow(a, stamp)
        if not is_test_artwork(a, aid, title, pre_a):
            record("사전", "생성된 작품이 이번 테스트 작품인지", False, "불일치 → 이후 단계 중단")
            aid = None  # 정리 단계에서도 이 ID는 건드리지 않는다
            return
        record("사전", "생성된 작품이 이번 테스트 작품인지", True)
        art = a.api.get(f"{API}/artworks/{aid}").json()
        record(
            "저장",
            "시험 조건",
            (art["paper_size"], art["exam_conditions"], art["time_limit_minutes"])
            == ("4절", "제시물 2개 이상 사용", 240),
        )
        record(
            "저장",
            "표현 방식(정의 순서)·의도",
            art["expression_methods"] == ["SCALE", "ROTATE"]
            and art["expression_intent"].startswith("유리컵을"),
            str(art["expression_methods"]),
        )
        record("저장", "원본 2장 업로드 (실제 Storage)", len(refs(a, aid)) == 2)
        record("분리", "작품 사진 수 0 (원본은 별도)", art["photo_count"] == 0)

        # 3) 단계 사진 + 모바일 상세 비교
        stage_id = (art.get("stage_plan") or art.get("stages") or [{}])[0].get("id")
        st, _ = api_upload(a, aid, "stage", (230, 120, 20), kind="STAGE", stage_id=stage_id)
        record("분리", "단계 사진 1장 업로드", st == 200, f"HTTP {st}")
        art = a.api.get(f"{API}/artworks/{aid}").json()
        record(
            "분리",
            "단계 사진은 photo_count, 원본은 그대로 2장",
            art["photo_count"] == 1 and len(refs(a, aid)) == 2,
        )
        a.go(f"/artworks/{aid}")
        figs = a.page.locator("figure")
        ok = (
            figs.count() == 2
            and a.page.get_by_role("img", name="원본 제시물").is_visible()
            and a.page.get_by_role("img", name="내 작품").is_visible()
        )
        record("비교", "모바일 상세 원본↔내 작품 2칸", ok)
        if ok:
            b1, b2 = figs.nth(0).bounding_box(), figs.nth(1).bounding_box()
            record("비교", "모바일에서 나란히", abs(b1["y"] - b2["y"]) < 2 and b1["x"] < b2["x"])
        record(
            "비교",
            "조건·의도 표시",
            a.page.get_by_text("4절").first.is_visible()
            and a.page.get_by_text("확대·축소 · 회전·기울이기").first.is_visible(),
        )
        record(
            "비교",
            "모바일 가로 스크롤·서버 오류 없음",
            not a.hscroll() and not a.errors,
            str(a.errors[:2]),
        )
        a.page.screenshot(path=str(out / "v11-prod-detail-mobile.png"), full_page=True)

        # 4) 수정: 교체·삭제·추가·의도 수정
        a.go(f"/artworks/{aid}/edit")
        before = [p["id"] for p in refs(a, aid)]
        with a.page.expect_file_chooser() as fc:
            a.page.get_by_role("button", name="원본 1 교체").click()
        fc.value.set_files([png_file("ref1b.png", (120, 40, 150))])
        a.page.wait_for_timeout(4000)
        after = [p["id"] for p in refs(a, aid)]
        record(
            "수정",
            "교체: 같은 자리 새 사진",
            len(after) == 2 and after[0] != before[0] and after[1] == before[1],
        )
        a.page.get_by_role("button", name="원본 2 삭제").click()
        a.page.wait_for_timeout(3000)
        record("수정", "삭제", [p["id"] for p in refs(a, aid)] == after[:1])
        with a.page.expect_file_chooser() as fc:
            a.page.get_by_role("button", name="사진 추가").click()
        fc.value.set_files([png_file("ref3.png", (20, 140, 140))])
        a.page.wait_for_timeout(4000)
        record("수정", "추가", len(refs(a, aid)) == 2)
        a.page.get_by_role("button", name="회전·기울이기").click()
        a.page.get_by_label("의도 설명").fill("")
        a.page.get_by_role("button", name="저장하기").click()
        a.page.wait_for_url(ARTWORK_URL, timeout=30000)
        art = a.api.get(f"{API}/artworks/{aid}").json()
        record(
            "수정",
            "의도 수정 저장",
            art["expression_methods"] == ["SCALE"]
            and art["expression_intent"] is None
            and art["paper_size"] == "4절",
            str(art["expression_methods"]),
        )

        # 5) 최대 5장
        colors = [(200, 60, 60), (60, 200, 60), (60, 60, 200)]
        for i, rgb in enumerate(colors):
            st, ticket = api_upload(a, aid, "reference", rgb)
            if ticket and ref_path is None:
                ref_path = ticket["upload"]["path"]
            record("최대", f"API 원본 추가 {3 + i}번째", st == 200, f"HTTP {st}")
        res = a.api.post(
            f"{API}/artworks/{aid}/reference-photos",
            data={"content_type": "image/png", "file_size": 1000, "file_name": "x.png"},
        )
        record(
            "최대",
            "6번째 요청 거절",
            res.status in (409, 422) and len(refs(a, aid)) == 5,
            f"HTTP {res.status}",
        )

        # 6) 비교 입력 + 데스크톱 상세
        ci = a.api.get(f"{API}/artworks/{aid}/comparison-input")
        cj = ci.json() if ci.status == 200 else {}
        record(
            "비교",
            "comparison-input 준비",
            ci.status == 200 and cj["readiness"]["ready"] and len(cj["references"]) == 5,
            f"HTTP {ci.status}",
        )
        d = Session(pw, browser, creds["a_email"], creds["a_pw"], DESKTOP)
        d.go(f"/artworks/{aid}")
        figs = d.page.locator("figure")
        if figs.count() == 2:
            b1, b2 = figs.nth(0).bounding_box(), figs.nth(1).bounding_box()
            record("비교", "데스크톱 나란히", abs(b1["y"] - b2["y"]) < 2 and b1["x"] < b2["x"])
        else:
            record("비교", "데스크톱 나란히", False, f"figure {figs.count()}개")
        d.page.screenshot(path=str(out / "v11-prod-detail-desktop.png"), full_page=True)
        d.close()

        # 7) B 접근 차단 (B의 요청은 모두 실패해야 한다 → 데이터 변화 없음)
        rid = refs(a, aid)[0]["id"]
        codes = {
            "상세": b.api.get(f"{API}/artworks/{aid}").status,
            "원본 목록": b.api.get(
                f"{API}/artworks/{aid}/reference-photos?include_urls=true"
            ).status,
            "비교 입력": b.api.get(f"{API}/artworks/{aid}/comparison-input").status,
            "업로드 요청": b.api.post(
                f"{API}/artworks/{aid}/reference-photos",
                data={"content_type": "image/png", "file_size": 1000},
            ).status,
            "삭제": b.api.delete(f"{API}/artworks/{aid}/reference-photos/{rid}").status,
        }
        record(
            "차단",
            "B의 API 요청 모두 404",
            all(c == 404 for c in codes.values()),
            json.dumps(codes, ensure_ascii=False),
        )
        record("차단", "A 원본 여전히 5장", len(refs(a, aid)) == 5)
        if ref_path:
            own = a.storage("GET", f"authenticated/artworks/{ref_path}", a.token)
            other = b.storage("GET", f"authenticated/artworks/{ref_path}", b.token)
            sign = b.storage("POST", f"sign/artworks/{ref_path}", b.token)
            anon = b.storage("GET", f"authenticated/artworks/{ref_path}", None)
            record("차단", "대조: A 본인 Storage 읽기", own == 200, f"HTTP {own}")
            record(
                "차단",
                "B Storage 직접 읽기·서명·anon 거절",
                own == 200 and min(other, sign, anon) >= 400,
                f"read={other} sign={sign} anon={anon}",
            )
    finally:
        # 8) 정리: 이번 실행의 고유 제목 + 실행 전 스냅샷에 없던 ID만 삭제
        #    (생성 직후 화면 이동이 실패해 aid를 못 받은 경우도 제목으로 찾아 정리)
        try:
            targets = [aid] if aid else []
            if not targets:
                now_a = snapshot(a)
                targets = [
                    i for i in now_a if i not in pre_a and json.loads(now_a[i])["title"] == title
                ]
            for tid in targets:
                if not is_test_artwork(a, tid, title, pre_a):
                    record(
                        "정리", f"삭제 대상 검증 {tid[:8]}…", False, "테스트 작품 아님 → 삭제 안 함"
                    )
                    continue
                res = a.api.delete(f"{API}/artworks/{tid}")
                record("정리", "테스트 작품 삭제", res.status == 204, f"HTTP {res.status}")
                record("정리", "삭제 후 API 404", a.api.get(f"{API}/artworks/{tid}").status == 404)
            if ref_path:
                gone = a.storage("GET", f"authenticated/artworks/{ref_path}", a.token)
                record("정리", "원본 Storage 파일 삭제됨", gone >= 400, f"HTTP {gone}")
            # 기존 데이터 무변경: A의 기존 작품·B의 작품 목록 응답이 실행 전과 완전히 같아야 한다
            post_a, post_b = snapshot(a), snapshot(b)
            changed = [i[:8] for i, v in pre_a.items() if post_a.get(i) != v]
            record(
                "보존",
                f"A 기존 작품 {len(pre_a)}개 변경 없음",
                not changed,
                f"변경: {changed}" if changed else "",
            )
            record("보존", "B 작품 변경 없음", post_b == pre_b)
            extra = [i[:8] for i in post_a if i not in pre_a]
            record(
                "보존", "A에 남은 테스트 작품 없음", not extra, f"남음: {extra}" if extra else ""
            )
        finally:
            a.close()
            b.close()


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--confirm-write", action="store_true", help="운영 DB·Storage에 실제로 기록한다"
    )
    ap.add_argument("--out", required=True, help="스크린샷·결과 JSON 폴더 (저장소 밖 권장)")
    args = ap.parse_args()
    if not args.confirm_write:
        print(PLAN)
        print("--confirm-write 가 없어 아무것도 실행하지 않았습니다.")
        return 0
    creds = {
        "a_email": os.environ.get("ARTMATE_STUDENT_EMAIL"),
        "a_pw": os.environ.get("ARTMATE_STUDENT_PASSWORD"),
        "b_email": os.environ.get("ARTMATE_OTHER_EMAIL"),
        "b_pw": os.environ.get("ARTMATE_OTHER_PASSWORD"),
    }
    if not all(creds.values()):
        print("ARTMATE_STUDENT_* 와 ARTMATE_OTHER_* 환경변수가 모두 필요합니다.", file=sys.stderr)
        return 2
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            run(pw, browser, creds, out)
        finally:
            browser.close()
    (out / "v11-prod-results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    fails = [r for r in results if r["status"] == "FAIL"]
    print(
        f"\n합계: PASS {sum(r['status'] == 'PASS' for r in results)} / FAIL {len(fails)}"
        f" / SKIP {sum(r['status'] == 'SKIP' for r in results)}"
    )
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

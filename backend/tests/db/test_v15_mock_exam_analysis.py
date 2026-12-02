"""v1.5 실기 모의고사: 9개 대학·시연용 경향, 학년도→학과 선택(공통 실기 매핑),
합격작 등록·분석·집계·경향,
학생 비교 분석(동의·중복 방지·실패/재시도·사진 변경), 내부 데이터 비공개, 아카이브·성장 리포트 연동.

외부 AI는 FakeVision으로 대체한다 (실제 Gemini 호출 없음, 비용 0).
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.mock_exam_analysis.store import PrivateStore
from app.services.mock_exam_analysis import AcceptedWorkPipeline
from app.worker.runner import JobRunner
from scripts.mock_exam_catalog import import_catalog
from tests.db.test_v097_stages import _photo
from tests.db.test_v14_mock_exams import _get, _sql, assert_student_safe
from tests.fake_ai import FakeFetcher, FakeVision
from tests.fake_storage import FakeStorage

API = "/api/v1/mock-exams"
DATA = Path(__file__).resolve().parents[2] / "data" / "mock_exam"
UNIT = "공통 실기 그룹 (산업·실내·패션·조형예술)"
GROUP_DEPTS = ["산업디자인학과", "실내디자인학과", "패션디자인학과", "조형예술학과"]
NINE = [
    "건국대학교",
    "경희대학교",
    "국민대학교",
    "단국대학교",
    "서울과학기술대학교",
    "서울대학교",
    "숙명여자대학교",
    "이화여자대학교",
    "중앙대학교",
]


@pytest.fixture
def storage(app) -> FakeStorage:  # type: ignore[no-untyped-def]
    return app.state.storage


@pytest.fixture
async def catalog(app, client):  # type: ignore[no-untyped-def]
    async with app.state.database.session_factory() as session:
        for name in ("universities", "demo", "test_only", "real/konkuk", "demo_trends"):
            doc = json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
            await import_catalog(session, doc)
        await session.commit()


def _art(seed: int, size=(1400, 1000)) -> bytes:
    """합격작 대용 그림 (실제 합격작은 저장소에 없다)."""
    rng = np.random.default_rng(seed)
    img = Image.new("RGB", size, (240, 238, 232))
    d = ImageDraw.Draw(img)
    for _ in range(14):
        x, y = (int(v) for v in rng.integers(0, size[0], 2))
        r = int(rng.integers(40, 200))
        d.ellipse((x - r, y - r, x + r, y + r), fill=tuple(int(c) for c in rng.integers(0, 255, 3)))
        d.line(
            (x, y, int(rng.integers(0, size[0])), int(rng.integers(0, size[1]))),
            fill=(20, 20, 20),
            width=8,
        )
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _settings(app, **extra):  # type: ignore[no-untyped-def]
    app.state.settings = app.state.settings.model_copy(
        update={
            "mock_exam_analysis_enabled": True,
            "gemini_api_key": __import__("pydantic").SecretStr("test-key"),
            "openai_api_key": __import__("pydantic").SecretStr("test-key"),
            "mock_exam_common_min_works": 2,
        }
        | extra
    )
    return app.state.settings


@pytest.fixture
async def analyzed(app, catalog, tmp_path):  # type: ignore[no-untyped-def]
    """합격작 등록(학년도별 4장 + 거의 같은 이미지 1장) → 후보 탐색·특징·집계 → 경향 생성·공개."""
    settings = _settings(app, mock_exam_private_dir=str(tmp_path / "store"))
    items = []
    for year, seeds in ((2024, [1, 2, 3, 4]), (2025, [11, 12, 13, 14])):
        for seed in seeds:
            name = f"y{year}_{seed}.png"
            (tmp_path / name).write_bytes(_art(seed))
            items.append({"seed": seed, "year": year, "file": name})
    # 2025 재업로드(크롭): 거의 같은 이미지 → 제외
    dup = Image.open(io.BytesIO(_art(11))).crop((20, 15, 1380, 985)).resize((1400, 1000))
    dup.save(tmp_path / "dup.png")
    items.append({"seed": 99, "year": 2025, "file": "dup.png"})
    manifest = {
        "accepted_works": [
            {
                "exam": {
                    "university_slug": "konkuk",
                    "unit_name": UNIT,
                    "admission_year": it["year"],
                    "track": "EARLY",
                    "exam_title": "수시 공통 실기",
                },
                "file": it["file"],
                "source": "테스트 그림",
                "usage_rights": "테스트",
                "rights_status": "CONFIRMED",
                "source_university": "건국대학교",
                "source_campus": "글로컬캠퍼스",
                "caption_band": False,
            }
            for it in items
        ]
    }
    # 특징: 대각선·명암은 모든 작품, 회전 흐름은 2024만, 여백은 어디에도 없음
    vision = FakeVision(
        observe={
            "comp.intentional_negative_space": False,
            "comp.radial_or_spiral_flow": lambda digest: None,  # 불확실
        }
    )
    pipe = AcceptedWorkPipeline(
        app.state.database.session_factory,
        settings,
        PrivateStore(tmp_path / "store"),
        vision,
        log=lambda _: None,
    )
    stats = await pipe.register(manifest, tmp_path)
    exams = {}
    async with app.state.database.session_factory() as s:
        for year in (2024, 2025):
            exams[year] = await pipe.resolve_exam(
                s,
                {
                    "university_slug": "konkuk",
                    "unit_name": UNIT,
                    "admission_year": year,
                    "track": "EARLY",
                    "exam_title": "수시 공통 실기",
                },
            )
    for exam in exams.values():
        await pipe.discover(exam.id, "fake-pro")
        await pipe.analyze_exam(exam.id, "fake-pro")
        await pipe.aggregate_exam(exam.id, "fake-pro")
    trend = await pipe.build_trend(
        "konkuk",
        UNIT,
        "fake-pro",
        "fake-flash",
        basis="건국대학교 글로컬캠퍼스 2024·2025학년도 수시 합격작",
        publish=True,
    )
    return {"stats": stats, "exams": exams, "pipe": pipe, "vision": vision, "trend": trend}


# ============================================================================ 대학 선택


async def test_nine_universities_sorted_and_only_konkuk_open(  # type: ignore[no-untyped-def]
    app, client, actors, catalog
) -> None:
    student = await actors.signup()
    app.state.settings = app.state.settings.model_copy(update={"app_env": "production"})
    universities = await _get(client, student, "/universities")
    assert [u["name"] for u in universities] == NINE  # 정확히 9개, 가나다순 (테스트 대학 숨김)
    by_name = {u["name"]: u for u in universities}
    assert by_name["단국대학교"]["campus"] == "죽전"
    assert by_name["건국대학교"]["exam_data"] == "AVAILABLE"
    for name in NINE[1:]:
        card = by_name[name]
        assert card["exam_data"] == "PREPARING"
        assert card["trend"]["is_demo"] is True and card["trend"]["tags"]  # 시연용 예시
    summaries = {by_name[n]["trend"]["summary"] for n in NINE[1:]}
    assert len(summaries) == 8  # 대학마다 다른 문구
    assert by_name["건국대학교"]["trend"] is None  # 가짜 경향 없음 (분석 전)

    # 숨긴 대학은 목록·상세 모두 없음, 행은 남아 있음 (삭제 아님)
    hidden = await _sql(
        app, "SELECT name, is_active FROM universities WHERE slug IN ('skku','hanyang-erica')"
    )
    assert sorted(hidden) == [("성균관대학교", False), ("한양대학교 ERICA", False)]

    # 준비되지 않은 대학: 학년도·학과·실기고사 없음 → 응시할 실기고사 ID 자체가 없다
    sel = await _get(client, student, f"/universities/{by_name['경희대학교']['id']}/selection")
    assert sel["years"] == [] and sel["offerings"] == [] and sel["departments"] == []


async def test_selection_years_departments_and_shared_exam(  # type: ignore[no-untyped-def]
    app, client, actors, catalog
) -> None:
    student = await actors.signup()
    konkuk = (await _get(client, student, "/universities?q=건국"))[0]
    sel = await _get(client, student, f"/universities/{konkuk['id']}/selection")
    assert sel["years"] == [2025, 2024]
    assert sel["tracks"] == ["EARLY", "REGULAR"]
    names = [d["name"] for d in sel["departments"]]
    assert names == [
        "커뮤니케이션디자인학과",
        "산업디자인학과",
        "의상디자인학과-인문계",
        "의상디자인학과-예체능계",
        "리빙디자인학과",
        "현대미술학과",
        "영상디자인학과",
        "영화예술학과",
        "실내디자인학과",
        "패션디자인학과",
        "조형예술학과",
    ]
    years = {d["name"]: d["years"] for d in sel["departments"]}
    for name in GROUP_DEPTS:
        assert years[name] == [2025, 2024]
    assert all(years[n] == [] for n in names if n not in GROUP_DEPTS)  # 준비 중
    # 임시 단위(시연용 학과 A·B·C)는 숨겨짐
    assert not any(n.startswith("[임시]") for n in names)

    ids = {d["name"]: d["id"] for d in sel["departments"]}
    by = {(o["department_id"], o["admission_year"], o["track"]): o for o in sel["offerings"]}
    exam_2024 = {by[(ids[n], 2024, "EARLY")]["exams"][0]["id"] for n in GROUP_DEPTS}
    exam_2025 = {by[(ids[n], 2025, "EARLY")]["exams"][0]["id"] for n in GROUP_DEPTS}
    assert len(exam_2024) == 1 and len(exam_2025) == 1  # 네 학과 → 같은 실기고사
    assert exam_2024 != exam_2025  # 학년도별 실기고사 ID 분리
    assert not any(t == "REGULAR" for _, _, t in by)  # 정시는 데이터 없음 → 준비 중
    # 2025 산업·실내·패션은 시연용 연결, 조형예술은 자료 근거
    assert by[(ids["산업디자인학과"], 2025, "EARLY")]["demo_mapping"] is True
    assert by[(ids["조형예술학과"], 2025, "EARLY")]["demo_mapping"] is False
    assert by[(ids["실내디자인학과"], 2024, "EARLY")]["demo_mapping"] is False
    card = by[(ids["산업디자인학과"], 2024, "EARLY")]["exams"][0]
    # 고사 시간 4시간은 글로컬캠퍼스 입학처 공지로 확인 (v1.6), 문제 원문은 미공개 → 비워 둠
    assert "글로컬캠퍼스" in card["student_notice"] and card["time_limit_minutes"] == 240
    assert "실기 문제 원문은 공개되지 않아" in card["student_notice"]


async def test_start_keeps_chosen_department_and_rejects_unlinked(  # type: ignore[no-untyped-def]
    app, client, actors, catalog
) -> None:
    student = await actors.signup()
    konkuk = (await _get(client, student, "/universities?q=건국"))[0]
    sel = await _get(client, student, f"/universities/{konkuk['id']}/selection")
    ids = {d["name"]: d["id"] for d in sel["departments"]}
    exam_id = next(
        o["exams"][0]["id"]
        for o in sel["offerings"]
        if o["department_id"] == ids["실내디자인학과"] and o["admission_year"] == 2024
    )
    detail = await _get(
        client, student, f"/practical-exams/{exam_id}?department_id={ids['실내디자인학과']}"
    )
    assert detail["department"] == {
        "id": ids["실내디자인학과"],
        "name": "실내디자인학과",
        "demo_mapping": False,
    }
    # 데이터 없는 학과·다른 대학 학과로는 시작·조회 불가
    for bad in (ids["커뮤니케이션디자인학과"],):
        r = await client.post(
            f"{API}/attempts",
            json={"exam_id": exam_id, "department_id": bad},
            headers=student.headers,
        )
        assert r.status_code == 422 and r.json()["error"]["code"] == "MOCK_EXAM_DEPARTMENT_INVALID"
        r = await client.get(
            f"{API}/practical-exams/{exam_id}?department_id={bad}", headers=student.headers
        )
        assert r.status_code == 422

    started = await client.post(
        f"{API}/attempts",
        json={"exam_id": exam_id, "department_id": ids["실내디자인학과"]},
        headers=student.headers,
    )
    assert started.status_code == 201, started.text
    attempt = started.json()
    assert attempt["department_name"] == "실내디자인학과"
    artwork = (
        await client.get(f"/api/v1/artworks/{attempt['artwork_id']}", headers=student.headers)
    ).json()
    assert "실내디자인학과" in artwork["title"]
    listed = await _get(client, student, "/attempts")
    assert listed[0]["department_name"] == "실내디자인학과"
    # 다른 학생이 산업디자인학과로 같은 실기고사 → 같은 exam_id, 본인이 고른 학과명
    other = await actors.signup()
    r = await client.post(
        f"{API}/attempts",
        json={"exam_id": exam_id, "department_id": ids["산업디자인학과"]},
        headers=other.headers,
    )
    assert r.json()["exam_id"] == exam_id and r.json()["department_name"] == "산업디자인학과"


# ============================================================================ 합격작 분석


async def test_accepted_registration_analysis_aggregation_and_trend(  # type: ignore[no-untyped-def]
    app, client, actors, analyzed
) -> None:
    assert analyzed["stats"] == {
        "created": 8,
        "skipped_same": 0,
        "excluded_near_duplicate": 1,
        "excluded_quality": 0,
    }
    rows = await _sql(
        app,
        "SELECT original_filename, status, exclusion_reason, source_campus, analysis_status "
        "FROM accepted_works ORDER BY original_filename",
    )
    dup = next(r for r in rows if r[0] == "dup.png")
    assert dup[1] == "EXCLUDED" and "y2025_11.png" in dup[2]
    assert all(r[3] == "글로컬캠퍼스" for r in rows)
    assert {r[4] for r in rows if r[1] == "ACTIVE"} == {"SUCCEEDED"}

    # 다시 등록·분석해도 중복 저장·중복 호출 없음 (해시·버전·모델 캐시)
    pipe, vision = analyzed["pipe"], analyzed["vision"]
    before = len(vision.calls)
    tmp = Path(pipe.store.root).parent
    again = await pipe.register(json.loads(json.dumps({"accepted_works": []})), tmp)
    assert again["created"] == 0
    for exam in analyzed["exams"].values():
        stats = await pipe.analyze_exam(exam.id, "fake-pro")
        assert stats["analyzed"] == 0 and stats["cached"] == 4
        await pipe.discover(exam.id, "fake-pro")
    assert len(vision.calls) == before

    # 빈도는 Python이 센다: 대각선 4/4, 여백 0/4, 회전 흐름은 불확실 → 관찰 0
    e24 = analyzed["exams"][2024].id
    counts = dict(
        (r[0], (r[1], r[2]))
        for r in await _sql(
            app,
            "SELECT feature_key, frequency, sample_size FROM exam_common_features"
            " WHERE exam_id = :e",
            e=e24,
        )
    )
    assert counts["comp.diagonal_dynamic"] == (4, 4)
    assert counts["comp.intentional_negative_space"] == (0, 4)
    assert counts["comp.radial_or_spiral_flow"] == (0, 4)
    # 출제 소재 후보(감귤)는 버리고 표현 후보만 저장
    cands = await _sql(app, "SELECT label FROM art_feature_taxonomy WHERE key LIKE 'candidate.%'")
    assert {c[0] for c in cands} == {"띠 형태의 리듬 반복"}

    # 경향: 두 학년도 공통만, 숫자 없는 문구, 대학·단위 둘 다 공개
    trend = analyzed["trend"]
    both = [e["key"] for e in trend["stats"]["both"]]
    assert "comp.diagonal_dynamic" in both and "comp.intentional_negative_space" not in both
    assert trend["stats"]["tracks"] == ["EARLY"]
    assert set(trend["summary"]["used_feature_keys"]) <= set(both)

    student = await actors.signup()
    konkuk = (await _get(client, student, "/universities?q=건국"))[0]
    assert konkuk["trend"]["is_demo"] is False
    assert konkuk["trend"]["tags"] == ["강한 명암 대비", "역동적 구도"]
    assert "글로컬캠퍼스" in konkuk["trend"]["basis"]
    sel = await _get(client, student, f"/universities/{konkuk['id']}/selection")
    group = {d["name"]: d for d in sel["departments"]}
    assert all(group[n]["trend"]["tags"] == ["강한 명암 대비", "역동적 구도"] for n in GROUP_DEPTS)
    assert group["커뮤니케이션디자인학과"]["trend"] is None


# ============================================================================ 학생 분석


async def _submitted(
    app, client, actors, storage, dept="패션디자인학과", year=2024, birth="2000-01"
):  # type: ignore[no-untyped-def]
    student = await actors.signup()
    konkuk = (await _get(client, student, "/universities?q=건국"))[0]
    sel = await _get(client, student, f"/universities/{konkuk['id']}/selection")
    ids = {d["name"]: d["id"] for d in sel["departments"]}
    exam_id = next(
        o["exams"][0]["id"]
        for o in sel["offerings"]
        if o["department_id"] == ids[dept] and o["admission_year"] == year
    )
    attempt = (
        await client.post(
            f"{API}/attempts",
            json={"exam_id": exam_id, "department_id": ids[dept]},
            headers=student.headers,
        )
    ).json()
    artwork = (
        await client.get(f"/api/v1/artworks/{attempt['artwork_id']}", headers=student.headers)
    ).json()
    final_stage = artwork["stage_plan"][2]["id"]
    photo = (
        await _photo(client, storage, student, attempt["artwork_id"], stage_id=final_stage)
    ).json()
    # 분석에 쓰도록 사진 내용을 실제 그림으로 바꿔 둔다 (FakeStorage 메모리)
    path = next(p for p in storage.objects if photo["id"] in p or attempt["artwork_id"] in p)
    storage.objects[path] = _art(500)
    await _sql(
        app,
        "UPDATE artwork_photos SET sha256 = :h WHERE id = :p",
        h=__import__("hashlib").sha256(storage.objects[path]).hexdigest(),
        p=photo["id"],
    )
    done = await client.post(
        f"{API}/attempts/{attempt['id']}/submit",
        json={"final_photo_id": photo["id"]},
        headers=student.headers,
    )
    assert done.status_code == 200, done.text
    if birth:
        r = await client.post(
            "/api/v1/ai-processing-consents",
            json={
                "policy_version": app.state.settings.ai_mock_exam_consent_version,
                "agreed": True,
                "birth_year_month": birth,
                "purpose": "MOCK_EXAM_COMPARISON",
            },
            headers=student.headers,
        )
        assert r.status_code == 201, r.text
    return student, attempt, photo


def _runner(app, storage, vision):  # type: ignore[no-untyped-def]
    return JobRunner(
        app.state.database,
        app.state.settings,
        stt=None,
        llm=None,
        fetcher=FakeFetcher(storage),
        worker_id="w-v15",
        mock_exam_vision=vision,
    )


async def test_student_analysis_end_to_end(  # type: ignore[no-untyped-def]
    app, client, actors, storage, analyzed
) -> None:
    student, attempt, _ = await _submitted(app, client, actors, storage)
    base = f"{API}/attempts/{attempt['id']}"
    state = (await client.get(base, headers=student.headers)).json()["comparison"]
    assert state == {
        "enabled": True,
        "status": "NOT_REQUESTED",
        "reason": None,
        "can_request": True,
    }

    # 여러 번 눌러도 작업 1개 (중복 호출 방지)
    for _ in range(3):
        r = await client.post(f"{base}/analysis", headers=student.headers)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "QUEUED"
    jobs = await _sql(
        app, "SELECT count(*) FROM ai_processing_jobs WHERE job_type = 'MOCK_EXAM_ANALYZE'"
    )
    assert jobs[0][0] == 1

    vision = FakeVision()
    runner = _runner(app, storage, vision)
    assert await runner.run_once() is True
    assert len(vision.calls) == 2  # 학생 특징 1 + 피드백 1 (합격작은 다시 분석하지 않음)
    # v1.6 기본 공급자 OpenAI: 특징=gpt-6.1-terra, 글=gpt-6-luna
    assert {c["model"] for c in vision.calls} == {"gpt-6.1-terra", "gpt-6-luna"}

    detail = (await client.get(base, headers=student.headers)).json()
    assert_student_safe(detail)
    assert detail["comparison"]["status"] == "READY"
    fb = detail["feedback"]
    assert fb["common_traits"] and fb["similarities"] and fb["differences"] and fb["suggestions"]
    assert "2024학년도 수시" in fb["basis"] and "글로컬캠퍼스" in fb["basis"]
    assert detail["department_name"] == "패션디자인학과"

    # 결과가 있으면 다시 눌러도 호출 없음 (새로고침·재요청)
    r = await client.post(f"{base}/analysis", headers=student.headers)
    assert r.json()["status"] == "READY"
    assert await runner.run_once() is False

    # 내부 분석에는 지표·비교가 있고 학생 응답에는 없다
    internal = await _sql(
        app,
        "SELECT status, metrics IS NOT NULL, comparison IS NOT NULL, photo_sha256"
        " FROM mock_exam_internal_analyses",
    )
    assert internal[0][:3] == ("SUCCEEDED", True, True)
    text = json.dumps(detail, ensure_ascii=False)
    for word in ("saturation", "edge_density", "ratio", "observed_ids", "metric_positions", "%"):
        assert word not in text
    # 2024 응시는 2024 합격작 기준만
    exam_ids = {str(analyzed["exams"][2024].id)}
    calls = await _sql(
        app, "SELECT DISTINCT exam_id::text FROM mock_exam_ai_calls WHERE attempt_id IS NOT NULL"
    )
    assert {c[0] for c in calls} == exam_ids
    # 비용 기록
    usage = await _sql(
        app,
        "SELECT purpose, count(*) FROM mock_exam_ai_calls"
        " WHERE attempt_id IS NOT NULL GROUP BY purpose",
    )
    assert dict(usage) == {"STUDENT_FEATURES": 1, "STUDENT_FEEDBACK": 1}

    # 아카이브(작품 상세)에서도 결과 확인
    linked = await _get(client, student, f"/artworks/{attempt['artwork_id']}")
    assert linked["attempt"]["id"] == attempt["id"] and linked["comparison"]["status"] == "READY"

    # 성장 리포트 연동: AI 비교 피드백은 차이점 키만 별도 저장,
    # 강사 첨삭(feedback_notes)으로 세지 않음
    keys = await _sql(app, "SELECT improvement_keys FROM mock_exam_feedbacks")
    assert isinstance(keys[0][0], list)
    notes = await _sql(app, "SELECT count(*) FROM feedback_notes")
    assert notes[0][0] == 0

    # 다른 학생은 볼 수 없음
    other = await actors.signup()
    assert (await client.get(base, headers=other.headers)).status_code == 404
    assert (await client.post(f"{base}/analysis", headers=other.headers)).status_code == 404
    assert (
        await client.get(f"{API}/artworks/{attempt['artwork_id']}", headers=other.headers)
    ).status_code == 404


async def test_consent_minors_and_unsubmitted(  # type: ignore[no-untyped-def]
    app, client, actors, storage, analyzed
) -> None:
    # 동의 없음 → 요청 불가
    student, attempt, _ = await _submitted(app, client, actors, storage, birth=None)
    base = f"{API}/attempts/{attempt['id']}"
    state = (await client.get(base, headers=student.headers)).json()["comparison"]
    assert state["status"] == "CONSENT_REQUIRED" and state["reason"] == "NOT_CONSENTED"
    r = await client.post(f"{base}/analysis", headers=student.headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "AI_CONSENT_REQUIRED"

    # 만 14~17세: 청소년 AI가 꺼져 있으면 보내지 않음
    teen_birth = f"{__import__('datetime').date.today().year - 16}-01"
    teen, t_attempt, _ = await _submitted(app, client, actors, storage, birth=teen_birth)
    t_base = f"{API}/attempts/{t_attempt['id']}"
    state = (await client.get(t_base, headers=teen.headers)).json()["comparison"]
    assert state["status"] == "CONSENT_REQUIRED" and state["reason"] == "TEEN_NOT_ENABLED"
    # (개발 전용) 공급자가 바뀌면 이전 공급자 기준 동의는 쓰지 않는다 (OpenAI 동의 → Gemini 무효)
    app.state.settings = app.state.settings.model_copy(update={"mock_exam_provider": "gemini"})
    state = (await client.get(t_base, headers=teen.headers)).json()["comparison"]
    assert state["status"] == "CONSENT_REQUIRED" and state["reason"] == "NOT_CONSENTED"
    app.state.settings = app.state.settings.model_copy(update={"mock_exam_provider": "openai"})
    jobs = await _sql(
        app, "SELECT count(*) FROM ai_processing_jobs WHERE job_type = 'MOCK_EXAM_ANALYZE'"
    )
    assert jobs[0][0] == 0

    # 동의 철회되면 대기 중 작업은 보내기 전에 취소
    adult, a_attempt, _ = await _submitted(app, client, actors, storage)
    await client.post(f"{API}/attempts/{a_attempt['id']}/analysis", headers=adult.headers)
    revoke = await client.delete(
        "/api/v1/ai-processing-consents/me?purpose=MOCK_EXAM_COMPARISON", headers=adult.headers
    )
    assert revoke.status_code == 204
    vision = FakeVision()
    await _runner(app, storage, vision).run_once()
    assert vision.calls == []
    status = await _sql(
        app,
        "SELECT status, last_error_code FROM ai_processing_jobs WHERE job_type='MOCK_EXAM_ANALYZE'",
    )
    assert status[0] == ("CANCELLED", "AI_CONSENT_REVOKED")

    # 제출 전 응시는 분석 요청 불가
    s2 = await actors.signup()
    konkuk = (await _get(client, s2, "/universities?q=건국"))[0]
    sel = await _get(client, s2, f"/universities/{konkuk['id']}/selection")
    exam_id = sel["offerings"][0]["exams"][0]["id"]
    a2 = (
        await client.post(f"{API}/attempts", json={"exam_id": exam_id}, headers=s2.headers)
    ).json()
    assert a2["comparison"]["status"] == "NOT_SUBMITTED"
    r = await client.post(f"{API}/attempts/{a2['id']}/analysis", headers=s2.headers)
    assert r.json()["error"]["code"] == "MOCK_EXAM_NOT_SUBMITTED"


async def test_failure_retry_budget_and_photo_change(  # type: ignore[no-untyped-def]
    app, client, actors, storage, analyzed
) -> None:
    student, attempt, photo = await _submitted(
        app, client, actors, storage, dept="조형예술학과", year=2025
    )
    base = f"{API}/attempts/{attempt['id']}"
    await client.post(f"{base}/analysis", headers=student.headers)
    # 피드백에 수치가 섞여 나오면 검증 실패 → 재시도 2번 모두 실패 → FAILED
    # (가짜 결과를 보여 주지 않음)
    bad = {
        "common_traits": "합격작의 80%가 대각선 구도입니다. 좋아요.",
        "similarities": "x" * 30,
        "differences": "y" * 30,
        "suggestions": "z" * 30,
        "similar_keys": [],
        "different_keys": [],
    }
    vision = FakeVision(feedback_outcomes=[bad, bad, bad])
    runner = _runner(app, storage, vision)
    await runner.run_once()
    detail = (await client.get(base, headers=student.headers)).json()
    assert detail["comparison"]["status"] == "FAILED"
    assert (
        detail["comparison"]["reason"] == "FEEDBACK_FORBIDDEN_TERM"
        and detail["comparison"]["can_request"]
    )
    assert detail["feedback"] is None

    # 다시 요청 → 성공
    r = await client.post(f"{base}/analysis", headers=student.headers)
    assert r.json()["status"] == "QUEUED"
    await _runner(app, storage, FakeVision()).run_once()
    assert (await client.get(base, headers=student.headers)).json()["comparison"][
        "status"
    ] == "READY"

    # 2025 응시 → 2025 합격작 기준만
    calls = await _sql(
        app,
        "SELECT DISTINCT exam_id::text FROM mock_exam_ai_calls WHERE attempt_id = :a",
        a=attempt["id"],
    )
    assert {c[0] for c in calls} == {str(analyzed["exams"][2025].id)}

    # 최종 완성작 사진을 교체(다시 열고 교체) → 예전 피드백을 새 사진 결과처럼 보여 주지 않음
    reopened = await client.post(
        f"/api/v1/artworks/{attempt['artwork_id']}/reopen", headers=student.headers
    )
    assert reopened.status_code == 200
    artwork = (
        await client.get(f"/api/v1/artworks/{attempt['artwork_id']}", headers=student.headers)
    ).json()
    replaced = await _photo(
        client,
        storage,
        student,
        attempt["artwork_id"],
        stage_id=artwork["stage_plan"][2]["id"],
        replaces_photo_id=photo["id"],
    )
    assert replaced.status_code == 200, replaced.text
    detail = (await client.get(base, headers=student.headers)).json()
    assert (
        detail["comparison"]["status"] == "STALE"
        and detail["comparison"]["reason"] == "FINAL_PHOTO_CHANGED"
    )
    assert detail["feedback"] is None

    # 예산 상한: 이미 대기 중인 요청은 Worker가 호출 없이 실패 처리
    s2, a2, _ = await _submitted(app, client, actors, storage)
    await client.post(f"{API}/attempts/{a2['id']}/analysis", headers=s2.headers)
    app.state.settings = app.state.settings.model_copy(update={"mock_exam_budget_usd": 0.0})
    v2 = FakeVision()
    await _runner(app, storage, v2).run_once()
    assert v2.calls == []
    state = (await client.get(f"{API}/attempts/{a2['id']}", headers=s2.headers)).json()[
        "comparison"
    ]
    assert state["status"] == "FAILED" and state["reason"] == "AI_BUDGET_EXCEEDED"
    # 새 요청은 작업을 만들기 전에 거절 (서비스 전체 이번 달 상한)
    s3, a3, _ = await _submitted(app, client, actors, storage)
    r = await client.post(f"{API}/attempts/{a3['id']}/analysis", headers=s3.headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "MOCK_EXAM_BUDGET_REACHED"


async def test_analysis_off_or_no_reference_shows_preparing(  # type: ignore[no-untyped-def]
    app, client, actors, storage, catalog
) -> None:
    # 합격작 분석이 없는 실기고사 → UNAVAILABLE (가짜 피드백 없음)
    _settings(app)
    student, attempt, _ = await _submitted(app, client, actors, storage)
    state = (await client.get(f"{API}/attempts/{attempt['id']}", headers=student.headers)).json()[
        "comparison"
    ]
    assert state["status"] == "UNAVAILABLE"
    r = await client.post(f"{API}/attempts/{attempt['id']}/analysis", headers=student.headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "MOCK_EXAM_ANALYSIS_UNAVAILABLE"
    # 기능 꺼짐 → PREPARING
    app.state.settings = app.state.settings.model_copy(update={"mock_exam_analysis_enabled": False})
    state = (await client.get(f"{API}/attempts/{attempt['id']}", headers=student.headers)).json()[
        "comparison"
    ]
    assert state["status"] == "PREPARING"


async def test_admin_overview_internal_only(  # type: ignore[no-untyped-def]
    app, client, actors, analyzed
) -> None:
    student = await actors.signup()
    path = "/api/v1/admin/mock-exams/analysis"
    assert (await client.get(path, headers=student.headers)).status_code == 403
    admin = await actors.admin()
    overview = (await client.get(path, headers=admin.headers)).json()
    assert overview["analysis_active"] is True
    by_year = {e["admission_year"]: e for e in overview["exams"]}
    assert by_year[2024]["analyzed"] == 4 and by_year[2025]["analyzed"] == 4
    assert by_year[2025]["works_by_status"] == {"ACTIVE": 4, "EXCLUDED": 1}
    assert all(e["reference_ready"] for e in overview["exams"])
    assert {u["purpose"] for u in overview["usage"]} >= {
        "ACCEPTED_FEATURES",
        "EXAM_DISCOVERY",
        "TREND_SUMMARY",
    }
    internal = (
        await client.get(
            f"/api/v1/admin/mock-exams/practical-exams/{analyzed['exams'][2025].id}/internal",
            headers=admin.headers,
        )
    ).json()
    assert len(internal["works"]) == 5 and internal["works"][0]["rights_status"] == "CONFIRMED"


# ============================================================================ 무료 등급 (Free Tier)


async def test_free_tier_sends_only_allowed_works_and_resumes_after_quota(  # type: ignore[no-untyped-def]
    app, client, actors, catalog, tmp_path, monkeypatch
) -> None:
    import asyncio as _asyncio

    from app.services.mock_exam_analysis import QuotaExhausted

    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(_asyncio, "sleep", fake_sleep)
    settings = _settings(
        app,
        mock_exam_provider="gemini",
        mock_exam_gemini_tier="free",
        mock_exam_private_dir=str(tmp_path / "store"),
    )
    items = []
    for i, allowed in enumerate([True, True, True, False]):
        (tmp_path / f"w{i}.png").write_bytes(_art(200 + i))
        items.append(
            {
                "exam": {
                    "university_slug": "konkuk",
                    "unit_name": UNIT,
                    "admission_year": 2024,
                    "track": "EARLY",
                    "exam_title": "수시 공통 실기",
                },
                "file": f"w{i}.png",
                "source": "t",
                "usage_rights": "t",
                "rights_status": "CONFIRMED",
                "free_tier_allowed": allowed,
                "caption_band": False,
            }
        )
    # 첫 작품 뒤 하루 한도(긴 retry) → 멈춤
    vision = FakeVision(rate_limits=[])
    pipe = AcceptedWorkPipeline(
        app.state.database.session_factory,
        settings,
        PrivateStore(tmp_path / "store"),
        vision,
        log=lambda _: None,
    )
    await pipe.register({"accepted_works": items}, tmp_path)
    async with app.state.database.session_factory() as s:
        exam = await pipe.resolve_exam(s, items[0]["exam"])
        works = await pipe._works(s, exam.id)
    assert len(works) == 3  # free_tier_allowed=false 작품은 무료 등급으로 보내지 않음

    candidates: list = []
    await pipe.analyze_work(works[0].id, "m", candidates)
    # 분당 한도(짧은 retry)는 기다렸다 다시 → 성공
    vision.rate_limits = [20.0]
    await pipe.analyze_work(works[1].id, "m", candidates)
    assert 22.0 in slept
    # 하루 한도(긴 retry) → QuotaExhausted로 멈춤 (유료 전환 없음), 그 작품은 실패로 표시하지 않음
    vision.rate_limits = [60000.0]
    with pytest.raises(QuotaExhausted):
        await pipe.analyze_exam(exam.id, "m")
    status = dict(await _sql(app, "SELECT original_filename, analysis_status FROM accepted_works"))
    assert status["w2.png"] == "PENDING" and status["w0.png"] == "SUCCEEDED"
    # 다음 실행: 끝난 작품은 건너뛰고 남은 것만
    before = len(vision.calls)
    stats = await pipe.analyze_exam(exam.id, "m")
    assert stats == {"analyzed": 1, "cached": 2, "failed": 0}
    assert len(vision.calls) == before + 1
    # 무료 등급 비용 기록은 0
    costs = await _sql(app, "SELECT DISTINCT estimated_cost_usd FROM mock_exam_ai_calls")
    assert [float(c[0]) for c in costs] == [0.0]


async def test_free_tier_never_sends_real_student_work(  # type: ignore[no-untyped-def]
    app, client, actors, storage, analyzed
) -> None:
    app.state.settings = app.state.settings.model_copy(
        update={"mock_exam_gemini_tier": "free", "mock_exam_provider": "gemini"}
    )
    await _sql(app, "UPDATE accepted_works SET free_tier_allowed = true")
    student, attempt, _ = await _submitted(app, client, actors, storage)
    await client.post(f"{API}/attempts/{attempt['id']}/analysis", headers=student.headers)
    vision = FakeVision()
    await _runner(app, storage, vision).run_once()
    assert vision.calls == []  # 학생 작품(합격작이 아닌 이미지)은 전송하지 않음
    state = (await client.get(f"{API}/attempts/{attempt['id']}", headers=student.headers)).json()
    assert state["comparison"]["status"] == "FAILED"
    assert state["comparison"]["reason"] == "FREE_TIER_STUDENT_BLOCKED"

    # 사용 허용된 합격작 이미지(시연용 업로드)는 통과
    s2, a2, photo = await _submitted(app, client, actors, storage)
    path = next(p for p in storage.objects if a2["artwork_id"] in p)
    storage.objects[path] = _art(1)  # analyzed 픽스처의 2024 합격작과 같은 그림
    await _sql(
        app,
        "UPDATE artwork_photos SET sha256 = :h WHERE id = :p",
        h=__import__("hashlib").sha256(storage.objects[path]).hexdigest(),
        p=photo["id"],
    )
    await client.post(f"{API}/attempts/{a2['id']}/analysis", headers=s2.headers)
    v2 = FakeVision()
    await _runner(app, storage, v2).run_once()
    assert len(v2.calls) == 2
    state = (await client.get(f"{API}/attempts/{a2['id']}", headers=s2.headers)).json()
    assert state["comparison"]["status"] == "READY"


async def test_parallel_analysis_no_duplicate_calls(  # type: ignore[no-untyped-def]
    app, client, actors, catalog, tmp_path
) -> None:
    """동시 호출(MOCK_EXAM_CONCURRENCY)로 분석해도 작품마다 정확히 1번 호출, 다시 실행하면 0번."""
    settings = _settings(
        app, mock_exam_concurrency=4, mock_exam_private_dir=str(tmp_path / "store")
    )
    items = []
    for i in range(6):
        (tmp_path / f"p{i}.png").write_bytes(_art(300 + i))
        items.append(
            {
                "exam": {
                    "university_slug": "konkuk",
                    "unit_name": UNIT,
                    "admission_year": 2025,
                    "track": "EARLY",
                    "exam_title": "수시 공통 실기",
                },
                "file": f"p{i}.png",
                "source": "t",
                "usage_rights": "t",
                "rights_status": "CONFIRMED",
                "caption_band": False,
            }
        )
    vision = FakeVision()
    pipe = AcceptedWorkPipeline(
        app.state.database.session_factory,
        settings,
        PrivateStore(tmp_path / "store"),
        vision,
        log=lambda _: None,
    )
    await pipe.register({"accepted_works": items}, tmp_path)
    async with app.state.database.session_factory() as s:
        exam = await pipe.resolve_exam(s, items[0]["exam"])
    # 후보 탐색: 출제 소재 후보만 나와 0개를 남겨도 다시 호출하지 않는다 (재분석 연쇄 방지)
    vision.discovery_all_subject = True
    assert await pipe.discover(exam.id, "m") == []
    assert await pipe.discover(exam.id, "m") == []
    discovery_calls = [c for c in vision.calls if c["images"] > 1]
    assert len(discovery_calls) == 1
    vision.calls.clear()
    assert await pipe.analyze_exam(exam.id, "m") == {"analyzed": 6, "cached": 0, "failed": 0}
    assert len(vision.calls) == 6
    assert await pipe.analyze_exam(exam.id, "m") == {"analyzed": 0, "cached": 6, "failed": 0}
    assert len(vision.calls) == 6
    rows = await _sql(
        app,
        "SELECT accepted_work_id, count(*) FROM accepted_work_features"
        " WHERE feature_key NOT LIKE 'note.%' GROUP BY 1",
    )
    assert len(rows) == 6 and len({r[1] for r in rows}) == 1  # 작품마다 같은 수의 특징 행


# ============================================================================ v1.6 공급자·한도·알림


async def test_v16_teen_guardian_limits_and_notification(  # type: ignore[no-untyped-def]
    app, client, actors, storage, analyzed
) -> None:
    """OpenAI(보호자 동의 조건) → 만 14~17세는 보호자 확인 뒤에만, 완료 알림, 학생별 하루 한도."""
    app.state.settings = app.state.settings.model_copy(
        update={
            "ai_teens_enabled": True,
            "ai_teen_guardian_identity_verified": True,
            "ai_teen_guardian_required": True,
            "mock_exam_user_daily_limit": 1,
        }
    )
    teen_birth = f"{__import__('datetime').date.today().year - 16}-01"
    teen, attempt, _ = await _submitted(app, client, actors, storage, birth=None)
    granted = await client.post(
        "/api/v1/ai-processing-consents",
        json={
            "policy_version": app.state.settings.ai_mock_exam_consent_version,
            "agreed": True,
            "birth_year_month": teen_birth,
            "purpose": "MOCK_EXAM_COMPARISON",
        },
        headers=teen.headers,
    )
    assert granted.status_code == 201, granted.text
    body = granted.json()
    assert body["is_valid"] is False and body["reason"] == "GUARDIAN_PENDING"
    base = f"{API}/attempts/{attempt['id']}"
    state = (await client.get(base, headers=teen.headers)).json()["comparison"]
    assert state["status"] == "CONSENT_REQUIRED" and state["reason"] == "GUARDIAN_PENDING"
    r = await client.post(f"{base}/analysis", headers=teen.headers)
    assert r.json()["error"]["code"] == "AI_CONSENT_REQUIRED"
    me = (
        await client.get(
            "/api/v1/ai-processing-consents/me?purpose=MOCK_EXAM_COMPARISON", headers=teen.headers
        )
    ).json()
    assert me["provider"] == "OPENAI"

    confirmed = await client.post(
        "/api/v1/guardian-consents/confirm",
        json={
            "token": body["guardian_token"],
            "guardian_name": "보호자",
            "relationship": "PARENT",
            "agreed": True,
        },
    )
    assert confirmed.status_code == 200, confirmed.text
    state = (await client.get(base, headers=teen.headers)).json()["comparison"]
    assert state["status"] == "NOT_REQUESTED" and state["can_request"]

    r = await client.post(f"{base}/analysis", headers=teen.headers)
    assert r.status_code == 200 and r.json()["status"] == "QUEUED"
    vision = FakeVision()
    await _runner(app, storage, vision).run_once()
    assert (await client.get(base, headers=teen.headers)).json()["comparison"]["status"] == "READY"
    # 완료 알림 → 결과 화면 링크 (다른 화면으로 가도 확인 가능)
    notes = (await client.get("/api/v1/notifications", headers=teen.headers)).json()
    items = notes["items"] if isinstance(notes, dict) else notes
    ready = [n for n in items if n["type"] == "MOCK_EXAM_READY"]
    assert len(ready) == 1 and ready[0]["mock_exam_attempt_id"] == attempt["id"]

    # 하루 한도 1: 같은 학생의 다음 요청은 외부 AI 호출·작업 생성 전에 거절
    from app.core.exceptions import ErrorCode, RateLimitedError
    from app.models.profile import Profile
    from app.services.mock_exams import MockExamService

    async with app.state.database.session_factory() as session:
        owner = await session.get(Profile, teen.user_id)
        svc = MockExamService(session, app.state.settings, storage)
        with pytest.raises(RateLimitedError) as exc:
            await svc._check_limits(owner)
        assert exc.value.code == ErrorCode.MOCK_EXAM_LIMIT_REACHED


async def test_v16_monthly_spend_is_per_provider(  # type: ignore[no-untyped-def]
    app, analyzed
) -> None:
    """이번 달 비용 상한은 현재 공급자 호출만 센다 (Gemini 비용이 OpenAI 상한에 섞이지 않음)."""
    from decimal import Decimal

    from app.services.mock_exam_analysis import monthly_spent

    async with app.state.database.session_factory() as session:
        before = await monthly_spent(session, app.state.settings)
    await _sql(
        app,
        "INSERT INTO mock_exam_ai_calls (id, purpose, model, status, input_tokens, output_tokens,"
        " latency_ms, estimated_cost_usd, created_at, updated_at) VALUES (gen_random_uuid(),"
        " 'STUDENT_FEATURES', 'gemini-3.1-pro-preview', 'OK', 0, 0, 0, 3.5, now(), now()),"
        " (gen_random_uuid(), 'STUDENT_FEATURES', 'gpt-6.1-terra', 'OK', 0, 0, 0, 0.25,"
        " now() - interval '62 days', now())",
    )
    async with app.state.database.session_factory() as session:
        after = await monthly_spent(session, app.state.settings)
        gemini = await monthly_spent(
            session, app.state.settings.model_copy(update={"mock_exam_provider": "gemini"})
        )
    # 지난달 OpenAI 0.25는 빠지고, Gemini 3.5는 OpenAI 합계에 섞이지 않는다
    assert after == before and gemini >= Decimal("3.5")


# ============================================================================ v1.6.1 안전장치


def _moderated(vision, flag_when):  # type: ignore[no-untyped-def]
    """글 입력에 flag_when 문자열이 있으면 harassment로 표시하는 가짜 Moderation."""
    import httpx

    from app.integrations.ai.safety import ModeratedVision, Moderator
    from tests.conftest import make_settings

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        texts = " ".join(p.get("text", "") for p in body["input"] if p["type"] == "text")
        hit = flag_when in texts
        return httpx.Response(
            200, json={"results": [{"flagged": hit, "categories": {"harassment": hit}}]}
        )

    return ModeratedVision(
        vision, Moderator(make_settings(openai_api_key="k"), transport=httpx.MockTransport(handler))
    )


async def test_flagged_feedback_is_hidden_and_auto_reported(  # type: ignore[no-untyped-def]
    app, client, actors, storage, analyzed
) -> None:
    student, attempt, _ = await _submitted(app, client, actors, storage)
    base = f"{API}/attempts/{attempt['id']}"
    assert (await client.post(f"{base}/analysis", headers=student.headers)).status_code == 200
    runner = _runner(app, storage, _moderated(FakeVision(), "suggestions"))
    assert await runner.run_once() is True

    detail = (await client.get(base, headers=student.headers)).json()
    assert detail["comparison"]["status"] == "FAILED"
    assert detail["comparison"]["reason"] == "AI_CONTENT_FLAGGED"
    assert detail.get("feedback") is None  # 걸린 글은 보여 주지 않음
    rows = await _sql(
        app,
        "SELECT source, target_type, reason, categories, job_id IS NOT NULL FROM ai_safety_reports",
    )
    assert rows == [("AUTO", "MOCK_EXAM", "AUTO_FLAGGED", ["harassment"], True)]
    # 이 테스트에는 운영자가 없으므로 알림 0건 (운영자 지정 전에는 로그 경고로만 남음)
    admin_notes = await _sql(
        app, "SELECT count(*) FROM notifications WHERE type = 'AI_SAFETY_REPORT'"
    )
    assert admin_notes[0][0] == 0


async def test_student_report_and_admin_review(  # type: ignore[no-untyped-def]
    client, actors
) -> None:
    import uuid as _uuid

    student = await actors.signup()
    other = await actors.signup()
    admin = await actors.admin()
    url = "/api/v1/ai-safety-reports"
    body = {"target_type": "MOCK_EXAM", "target_id": str(_uuid.uuid4()), "reason": "WRONG"}
    r = await client.post(url, json=body | {"note": "작품과 맞지 않아요"}, headers=student.headers)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "OPEN" and r.json()["source"] == "USER"
    bad = await client.post(url, json=body | {"target_type": "JOB"}, headers=student.headers)
    assert bad.status_code == 422
    bad = await client.post(url, json=body | {"reason": "AUTO_FLAGGED"}, headers=student.headers)
    assert bad.status_code == 422
    # 학생은 운영자 목록을 볼 수 없다
    assert (
        await client.get("/api/v1/admin/ai-safety-reports", headers=other.headers)
    ).status_code == 403
    listed = (await client.get("/api/v1/admin/ai-safety-reports", headers=admin.headers)).json()
    assert listed["total"] == 1 and listed["items"][0]["note"] == "작품과 맞지 않아요"
    rid = listed["items"][0]["id"]
    # v1.6.2 접수 → 검토 중 → 처리 완료, 상세 조회, 학생은 상세·상태 변경 불가
    adm = "/api/v1/admin/ai-safety-reports"
    assert (await client.get(f"{adm}/{rid}", headers=student.headers)).status_code == 403
    assert (
        await client.patch(f"{adm}/{rid}", json={"status": "RESOLVED"}, headers=student.headers)
    ).status_code == 403
    review = await client.patch(f"{adm}/{rid}", json={"status": "IN_REVIEW"}, headers=admin.headers)
    assert review.status_code == 200 and review.json()["status"] == "IN_REVIEW"
    assert review.json()["resolved_at"] is None
    in_review = (await client.get(f"{adm}?status=IN_REVIEW", headers=admin.headers)).json()
    assert in_review["total"] == 1
    detail = (await client.get(f"{adm}/{rid}", headers=admin.headers)).json()
    assert detail["note"] == "작품과 맞지 않아요" and detail["source"] == "USER"
    # 운영자 알림 (신고 내용 없이)
    notes = (await client.get("/api/v1/notifications", headers=admin.headers)).json()
    items = notes["items"] if isinstance(notes, dict) else notes
    assert any(n["type"] == "AI_SAFETY_REPORT" for n in items)
    assert not any(
        n["type"] == "AI_SAFETY_REPORT"
        for n in (await client.get("/api/v1/notifications", headers=other.headers)).json()["items"]
    )
    done = await client.post(
        f"/api/v1/admin/ai-safety-reports/{rid}/resolve",
        json={"resolution_note": "확인함"},
        headers=admin.headers,
    )
    assert done.status_code == 200 and done.json()["status"] == "RESOLVED"
    # 하루 신고 한도
    for _ in range(9):
        assert (await client.post(url, json=body, headers=student.headers)).status_code == 201
    assert (await client.post(url, json=body, headers=student.headers)).status_code == 429


async def test_worker_processes_mock_exam_jobs_in_parallel(  # type: ignore[no-untyped-def]
    app, client, actors, storage, analyzed
) -> None:
    """v1.6.2 두 학생의 분석을 동시에 처리 (예전에는 한 건씩 → 두 번째가 약 60초 더 기다림).
    같은 작업을 두 번 잡지 않는다 (DB SKIP LOCKED)."""
    import asyncio

    for _ in range(2):
        student, attempt, _ = await _submitted(app, client, actors, storage)
        r = await client.post(f"{API}/attempts/{attempt['id']}/analysis", headers=student.headers)
        assert r.json()["status"] == "QUEUED"

    class SlowVision(FakeVision):
        def __init__(self) -> None:
            super().__init__()
            self.in_flight = 0
            self.peak = 0

        async def generate(self, **kwargs):  # type: ignore[no-untyped-def]
            self.in_flight += 1
            self.peak = max(self.peak, self.in_flight)
            try:
                await asyncio.sleep(0.3)
                return await super().generate(**kwargs)
            finally:
                self.in_flight -= 1

    vision = SlowVision()
    stats = await _runner(app, storage, vision).run_batch(
        max_jobs=10, max_seconds=120, maintenance=False, parallel=3
    )
    assert stats["processed"] == 2
    assert vision.peak >= 2  # 두 작업이 겹쳐서 진행됨
    assert len(vision.calls) == 4  # 작업당 특징 1 + 글 1, 중복 호출 없음
    done = await _sql(
        app,
        "SELECT status, count(*) FROM ai_processing_jobs"
        " WHERE job_type = 'MOCK_EXAM_ANALYZE' GROUP BY status",
    )
    assert done == [("SUCCEEDED", 2)]


async def test_analysis_request_dispatches_worker_immediately(  # type: ignore[no-untyped-def]
    app, client, actors, storage, analyzed
) -> None:
    """v1.6.2 병목: 예전에는 분석 요청이 Worker 실행을 요청하지 않아 5분 주기 점검까지 대기
    (운영 약 170초). 이제 큐에 넣는 즉시 workflow_dispatch를 한 번 보낸다 (중복 요청 없음)."""
    from tests.db.test_worker_redispatch import GitHubMock, _dispatch_on

    github = GitHubMock()
    _dispatch_on(app, github)
    student, attempt, _ = await _submitted(app, client, actors, storage)
    base = f"{API}/attempts/{attempt['id']}"
    for _ in range(3):  # 여러 번 눌러도 작업 1개
        assert (await client.post(f"{base}/analysis", headers=student.headers)).status_code == 200
    dispatches = [c for c in github.calls if c.url.path.endswith("/dispatches")]
    assert len(dispatches) == 1
    jobs = await _sql(
        app, "SELECT count(*) FROM ai_processing_jobs WHERE job_type = 'MOCK_EXAM_ANALYZE'"
    )
    assert jobs[0][0] == 1


async def test_inline_processing_on_api_when_enabled(  # type: ignore[no-untyped-def]
    app, client, actors, storage, analyzed
) -> None:
    """v1.6.2 선택 기능: API 서버에서 요청 직후 바로 분석 (GitHub Actions 시작 대기 없음)."""
    import asyncio

    from pydantic import SecretStr

    from tests.db.test_worker_redispatch import GitHubMock, _dispatch_on

    github = GitHubMock()
    _dispatch_on(app, github, mock_exam_inline_on_api=True, openai_api_key=SecretStr("test-key"))
    vision = FakeVision()
    app.state.inline_mock_runner = _runner(app, storage, vision)
    app.state.inline_mock_slots = asyncio.Semaphore(2)
    student, attempt, _ = await _submitted(app, client, actors, storage)
    base = f"{API}/attempts/{attempt['id']}"
    r = await client.post(f"{base}/analysis", headers=student.headers)
    assert r.status_code == 200
    for _ in range(50):  # 응답 뒤 BackgroundTasks로 처리
        state = (await client.get(base, headers=student.headers)).json()["comparison"]
        if state["status"] == "READY":
            break
        await asyncio.sleep(0.1)
    assert state["status"] == "READY"
    assert len(vision.calls) == 2
    # 바로 처리했으므로 GitHub Actions 실행 요청은 보내지 않음
    assert not [c for c in github.calls if c.url.path.endswith("/dispatches")]

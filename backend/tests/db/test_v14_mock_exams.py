"""v1.4 실기 모의고사 1단계: 대학 선택 → 실기고사 선택 → 응시 → 완성작 제출.

- 카탈로그: 가져오기 스크립트(멱등), 대학 검색, 통합 실기·학과별·공동 그룹 분기, 경향(공개분만),
  DEMO 숨김 설정, 합격작은 '있는지'만
- 응시: 시작(작품·단계·타이머) · 같은 실기고사 이어서 진행 · 일시정지/재개 · 단계별 다중 사진 ·
  완성작 지정 검증 · 제출(멱등) · 제한 시간 초과도 제출 · 취소 · 아카이브에서 지운 작품
- 분리: 학생 응답에 내부 분석 값이 없음, 분석 요청(AI 작업)이 만들어지지 않음, 공개 전·기능 꺼짐
  상태에서는 피드백이 보이지 않음, 관리자 전용 내부 API
- 권한: 다른 학생 404, 강사 403
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text

from scripts.mock_exam_catalog import import_catalog
from tests.db.conftest import Actor
from tests.db.test_v097_stages import _note, _photo
from tests.fake_storage import FakeStorage

API = "/api/v1/mock-exams"
DATA = Path(__file__).resolve().parents[2] / "data" / "mock_exam"

# 학생 응답 어디에도 나오면 안 되는 내부 분석 키
INTERNAL_KEYS = {
    "similarity",
    "cosine",
    "embedding",
    "score",
    "percentile",
    "rank",
    "metrics",
    "metric_distribution",
    "frequency",
    "sample_size",
    "accepted_work_count",
    "accepted_works",
    "common_features",
    "observed_work_ids",
    "confidence",
    "analysis_version",
    "model",
    "pass_probability",
    "match_rate",
    "saturation",
    "contrast",
    "edge_density",
    "entropy",
}


def _keys(value: object) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


def assert_student_safe(payload: object) -> None:
    leaked = _keys(payload) & INTERNAL_KEYS
    assert not leaked, f"internal keys in student response: {leaked}"


@pytest.fixture
def storage(app) -> FakeStorage:  # type: ignore[no-untyped-def]
    return app.state.storage


@pytest.fixture
async def catalog(app, client):  # type: ignore[no-untyped-def]
    async with app.state.database.session_factory() as session:
        for name in ("universities", "demo", "test_only"):
            doc = json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
            await import_catalog(session, doc)
        await session.commit()


async def _sql(app, sql: str, **params):  # type: ignore[no-untyped-def]
    async with app.state.database.engine.begin() as conn:
        result = await conn.execute(text(sql), params)
        return result.all() if result.returns_rows else []


async def _get(client: httpx.AsyncClient, actor: Actor, path: str) -> object:
    response = await client.get(f"{API}{path}", headers=actor.headers)
    assert response.status_code == 200, response.text
    assert_student_safe(response.json())
    return response.json()


async def _konkuk_units(client, student) -> dict[str, dict]:  # type: ignore[no-untyped-def]
    universities = await _get(client, student, "/universities?q=건국")
    detail = await _get(client, student, f"/universities/{universities[0]['id']}")
    return {u["kind"]: u for u in detail["units"]}


async def _start(client, student, exam_id: str) -> httpx.Response:  # type: ignore[no-untyped-def]
    return await client.post(f"{API}/attempts", json={"exam_id": exam_id}, headers=student.headers)


async def _group_exam(client, student) -> dict:  # type: ignore[no-untyped-def]
    units = await _konkuk_units(client, student)
    exams = await _get(client, student, f"/units/{units['GROUP']['id']}/practical-exams")
    return exams[0]


# ============================================================================ 카탈로그


async def test_catalog_import_is_idempotent(  # type: ignore[no-untyped-def]
    app,
    client,
    catalog,
) -> None:
    async with app.state.database.session_factory() as session:
        for name in ("universities", "demo"):
            doc = json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
            stats = await import_catalog(session, doc)
            assert not any(k.endswith("_created") for k in stats), stats
        await session.commit()
    rows = await _sql(app, "SELECT count(*) FROM universities")
    # v1.5: 후보 11곳(표시 9 + 숨김 2) + 테스트 대학 1 — 다시 가져와도 늘지 않음
    assert rows[0][0] == 12


async def test_university_list_search_and_branches(  # type: ignore[no-untyped-def]
    client,
    actors,
    catalog,
) -> None:
    student = await actors.signup()
    universities = await _get(client, student, "/universities")
    assert len(universities) == 10  # v1.5: 9개 대학(가나다순) + 테스트 환경 전용 가상 대학
    assert universities[0]["name"] == "건국대학교"  # 가나다순 첫 번째
    by_name = {u["name"]: u for u in universities}

    konkuk = by_name["건국대학교"]
    assert konkuk["selection"] == "UNITS"
    assert konkuk["exam_data"] == "AVAILABLE"
    assert konkuk["trend"] is None  # 경향 분석 없음 → 화면: '합격작 경향 분석 준비 중'
    assert konkuk["logo_url"] is None  # 공식 로고 확인 전 → 기본 아이콘
    assert konkuk["data_status"] == "UNVERIFIED"

    ewha = by_name["이화여자대학교"]
    assert ewha["exam_data"] == "PREPARING"

    unified = by_name["ART MATE 테스트대학교"]
    assert unified["selection"] == "UNIFIED"
    assert unified["data_status"] == "DEMO"

    # 검색: 부분 일치·공백 무시·없는 이름·와일드카드 문자
    assert [u["name"] for u in await _get(client, student, "/universities?q=건국")] == [
        "건국대학교"
    ]
    assert [u["name"] for u in await _get(client, student, "/universities?q=건 국 대")] == [
        "건국대학교"
    ]
    # 캠퍼스로도 찾음 (단국대학교 죽전)
    assert [u["name"] for u in await _get(client, student, "/universities?q=죽전")] == [
        "단국대학교"
    ]
    # v1.5 목록에서 뺀 대학은 검색에도 나오지 않음 (행은 is_active=false로 보존)
    assert await _get(client, student, "/universities?q=ERICA") == []
    assert await _get(client, student, "/universities?q=없는대학") == []
    assert await _get(client, student, "/universities?q=%25") == []


async def test_units_departments_and_exams(  # type: ignore[no-untyped-def]
    client,
    actors,
    catalog,
) -> None:
    student = await actors.signup()
    units = await _konkuk_units(client, student)
    assert set(units) == {"DEPARTMENT", "GROUP"}
    assert units["DEPARTMENT"]["departments"] == ["[임시] 학과 A"]
    # 여러 학과가 같은 실기고사를 공유
    assert units["GROUP"]["departments"] == ["[임시] 학과 B", "[임시] 학과 C"]
    assert units["GROUP"]["exam_count"] == 2

    dept_exams = await _get(client, student, f"/units/{units['DEPARTMENT']['id']}/practical-exams")
    # 최신 학년도 먼저, 학년도·수시정시가 다르면 다른 실기고사
    # 2026은 수시·정시 둘 다 (같은 학년도에 전형이 둘이면 학생이 직접 고름)
    assert sorted((e["admission_year"], e["track_label"]) for e in dept_exams) == [
        (2025, "수시"),
        (2026, "수시"),
        (2026, "정시"),
    ]
    assert [e["admission_year"] for e in dept_exams] == [2026, 2026, 2025]
    group_exams = await _get(client, student, f"/units/{units['GROUP']['id']}/practical-exams")
    # 같은 학년도·전형에 실기 문제 2개 → 고유 ID로 구분
    assert len({e["id"] for e in group_exams}) == 2
    assert {e["admission_year"] for e in group_exams} == {2026}
    exam = group_exams[0]
    assert exam["has_accepted_works"] is False
    assert exam["topic"] is None and exam["materials_text"] is None  # 없는 정보는 채우지 않음
    assert exam["data_status"] == "DEMO"

    detail = await _get(client, student, f"/practical-exams/{exam['id']}")
    assert detail["university"]["name"] == "건국대학교"
    assert detail["unit"]["departments"] == ["[임시] 학과 B", "[임시] 학과 C"]
    assert detail["materials"] == []
    assert detail["source_note"] is None
    assert "실제 건국대학교 출제 문제가 아닙니다" in detail["prompt_text"]

    missing = await client.get(f"{API}/practical-exams/{uuid.uuid4()}", headers=student.headers)
    assert missing.status_code == 404


async def test_trend_only_published_and_accepted_works_as_flag(  # type: ignore[no-untyped-def]
    app,
    client,
    actors,
    catalog,
) -> None:
    student = await actors.signup()
    units = await _konkuk_units(client, student)
    unit_id = units["GROUP"]["id"]
    uni_id = (await _get(client, student, "/universities?q=건국"))[0]["id"]
    await _sql(
        app,
        "INSERT INTO trend_summaries (id, university_id, unit_id, tags, summary, status) VALUES "
        "(gen_random_uuid(), :u, :unit, ARRAY['초안'], '초안 요약', 'DRAFT')",
        u=uni_id,
        unit=unit_id,
    )
    assert (await _konkuk_units(client, student))["GROUP"]["trend"] is None
    await _sql(
        app,
        "INSERT INTO trend_summaries (id, university_id, unit_id, tags, summary, status, "
        "published_at) VALUES (gen_random_uuid(), :u, :unit, ARRAY['태그1','태그2'], "
        "'공개 요약', 'PUBLISHED', now())",
        u=uni_id,
        unit=unit_id,
    )
    group = (await _konkuk_units(client, student))["GROUP"]
    assert group["trend"] == {
        "tags": ["태그1", "태그2"],
        "summary": "공개 요약",
        "is_demo": False,  # v1.5: 시연용 예시 여부 (기본 UNVERIFIED = 실제 분석)
        "basis": None,
    }
    card = (await _get(client, student, "/universities?q=건국"))[0]
    assert card["unit_trends_available"] is True
    assert card["trend"] is None  # 대학 전체 경향은 없음

    # 합격작: 학생에게는 여부만 (이미지·개수·특징 없음)
    exam_id = (await _get(client, student, f"/units/{unit_id}/practical-exams"))[0]["id"]
    for i in range(2):
        await _sql(
            app,
            "INSERT INTO accepted_works (id, exam_id, original_path, sha256, source, "
            "usage_rights, status, data_status) VALUES (gen_random_uuid(), :e, :p, :h, "
            "'test', 'test', 'ACTIVE', 'DEMO')",
            e=exam_id,
            p=f"accepted/{i}.png",
            h=f"{i:064d}",
        )
    await _sql(
        app,
        "INSERT INTO exam_common_features (id, exam_id, feature_key, category, frequency, "
        "sample_size, analysis_version, computed_at, observed_work_ids) VALUES "
        "(gen_random_uuid(), :e, 'color.variety', 'COLOR_USE', 2, 2, 't1', now(), '{}')",
        e=exam_id,
    )
    detail = await _get(client, student, f"/practical-exams/{exam_id}")
    assert detail["has_accepted_works"] is True
    assert "accepted" not in json.dumps(detail).replace("has_accepted_works", "")

    # 내부 현황은 관리자만
    path = f"/api/v1/admin/mock-exams/practical-exams/{exam_id}/internal"
    assert (await client.get(path, headers=student.headers)).status_code == 403
    admin = await actors.admin()
    internal = await client.get(path, headers=admin.headers)
    assert internal.status_code == 200, internal.text
    assert internal.json()["accepted_work_count"] == 2
    assert internal.json()["common_features"][0]["frequency"] == 2
    assert internal.json()["analysis_enabled"] is False


async def test_demo_hidden_when_disabled(  # type: ignore[no-untyped-def]
    app,
    client,
    actors,
    catalog,
) -> None:
    student = await actors.signup()
    exam = await _group_exam(client, student)
    app.state.settings = app.state.settings.model_copy(update={"mock_exam_show_demo": False})
    universities = await _get(client, student, "/universities")
    assert "ART MATE 테스트대학교" not in {u["name"] for u in universities}
    konkuk = next(u for u in universities if u["name"] == "건국대학교")
    assert konkuk["exam_data"] == "PREPARING"
    assert (await _get(client, student, f"/universities/{konkuk['id']}"))["units"] == []
    assert (
        await client.get(f"{API}/practical-exams/{exam['id']}", headers=student.headers)
    ).status_code == 404
    assert (await _start(client, student, exam["id"])).status_code == 404


async def test_test_only_university_hidden_outside_test_env(  # type: ignore[no-untyped-def]
    app,
    client,
    actors,
    catalog,
) -> None:
    """가상의 ART MATE 테스트대학교는 development/test에서만 보인다 (staging/production 숨김)."""
    student = await actors.signup()
    universities = await _get(client, student, "/universities")
    unified = next(u for u in universities if u["name"] == "ART MATE 테스트대학교")
    detail = await _get(client, student, f"/universities/{unified['id']}")
    unit_id = detail["units"][0]["id"]
    exam = (await _get(client, student, f"/units/{unit_id}/practical-exams"))[0]

    for env in ("staging", "production"):
        app.state.settings = app.state.settings.model_copy(update={"app_env": env})
        names = {u["name"] for u in await _get(client, student, "/universities")}
        assert "ART MATE 테스트대학교" not in names
        assert "건국대학교" in names  # 시연용 DEMO 단위는 별도 설정(MOCK_EXAM_SHOW_DEMO)
        for path in (
            f"/universities/{unified['id']}",
            f"/units/{unit_id}/practical-exams",
            f"/practical-exams/{exam['id']}",
        ):
            assert (await client.get(f"{API}{path}", headers=student.headers)).status_code == 404
        assert (await _start(client, student, exam["id"])).status_code == 404


def test_importer_flags_test_only_file() -> None:
    from scripts.mock_exam_catalog import test_only_slugs

    load = lambda n: json.loads((DATA / f"{n}.json").read_text(encoding="utf-8"))  # noqa: E731
    assert test_only_slugs(load("test_only")) == ["test-artmate-unified"]
    assert test_only_slugs(load("demo")) == []
    assert test_only_slugs(load("universities")) == []


async def test_only_students(client, actors, catalog) -> None:  # type: ignore[no-untyped-def]
    instructor = await actors.signup("INSTRUCTOR")
    assert (await client.get(f"{API}/universities", headers=instructor.headers)).status_code == 403
    anonymous = actors.anonymous_token()
    assert (await client.get(f"{API}/universities", headers=anonymous.headers)).status_code == 403
    assert (await client.get(f"{API}/universities")).status_code == 401


# ============================================================================ 응시


async def test_attempt_full_flow(  # type: ignore[no-untyped-def]
    app,
    client,
    actors,
    catalog,
    storage,
) -> None:
    student = await actors.signup()
    exam = await _group_exam(client, student)

    started = await _start(client, student, exam["id"])
    assert started.status_code == 201, started.text
    attempt = started.json()
    assert_student_safe(attempt)
    assert attempt["status"] == "IN_PROGRESS"
    assert attempt["exam"]["id"] == exam["id"]
    assert attempt["timer"]["state"] == "RUNNING"
    assert attempt["time_limit_minutes"] == 240
    assert attempt["comparison"] == {
        "enabled": False,
        "status": "PREPARING",
        "reason": None,
        "can_request": False,
    }
    assert attempt["feedback"] is None

    # 작품: 모의고사 분류, 실기고사 정보, 스케치·중간·완성 단계
    artwork_id = attempt["artwork_id"]
    artwork = (await client.get(f"/api/v1/artworks/{artwork_id}", headers=student.headers)).json()
    assert artwork["work_category"] == "MOCK_EXAM"
    assert artwork["practical_type"] == "BASIC_DESIGN"
    assert artwork["time_limit_minutes"] == 240
    assert "건국대학교 2026학년도 정시 실기 모의고사" in artwork["title"]
    stages = artwork["stage_plan"]
    assert [s["name"] for s in stages] == ["스케치", "중간", "완성"]

    # 같은 실기고사를 다시 시작하면 이어서 진행 (새 작품 없음)
    again = await _start(client, student, exam["id"])
    assert again.status_code == 200
    assert again.json()["id"] == attempt["id"]

    # 임시 저장 = 타이머 일시정지 → 다시 열면 서버 기준으로 복원 → 재개
    timer_path = f"/api/v1/artworks/{artwork_id}/timer/events"
    paused = await client.post(timer_path, json={"event": "PAUSE"}, headers=student.headers)
    assert paused.status_code == 200, paused.text
    reopened = await _get(client, student, f"/attempts/{attempt['id']}")
    assert reopened["timer"]["state"] == "PAUSED"
    resumed = await client.post(timer_path, json={"event": "RESUME"}, headers=student.headers)
    assert resumed.status_code == 200

    # 단계별 사진 (스케치 1장, 중간 생략, 완성 2장)
    sketch = await _photo(client, storage, student, artwork_id, stage_id=stages[0]["id"])
    assert sketch.status_code == 200, sketch.text
    finals = []
    for _ in range(2):
        r = await _photo(client, storage, student, artwork_id, stage_id=stages[2]["id"])
        assert r.status_code == 200, r.text
        finals.append(r.json()["id"])

    submit = f"{API}/attempts/{attempt['id']}/submit"
    # 완성 단계가 아닌 사진·없는 사진은 최종 완성작이 될 수 없음
    for photo_id in (sketch.json()["id"], str(uuid.uuid4())):
        bad = await client.post(submit, json={"final_photo_id": photo_id}, headers=student.headers)
        assert bad.status_code == 409
        assert bad.json()["error"]["code"] == "MOCK_EXAM_FINAL_PHOTO_INVALID"

    done = await client.post(submit, json={"final_photo_id": finals[1]}, headers=student.headers)
    assert done.status_code == 200, done.text
    result = done.json()
    assert_student_safe(result)
    assert result["status"] == "SUBMITTED"
    assert result["final_photo_id"] == finals[1]
    assert result["timer"]["state"] == "STOPPED"
    assert result["elapsed_seconds"] is not None
    assert result["over_time_limit"] is False
    assert result["comparison"]["enabled"] is False
    assert result["feedback"] is None

    artwork = (await client.get(f"/api/v1/artworks/{artwork_id}", headers=student.headers)).json()
    assert artwork["work_status"] == "COMPLETED"

    # 다시 보내도 같은 결과 (멱등), 다른 사진으로 바꾸기는 거부
    same = await client.post(submit, json={"final_photo_id": finals[1]}, headers=student.headers)
    assert same.status_code == 200
    other = await client.post(submit, json={"final_photo_id": finals[0]}, headers=student.headers)
    assert other.status_code == 409
    assert other.json()["error"]["code"] == "MOCK_EXAM_NOT_IN_PROGRESS"

    # 기록
    in_progress = await _get(client, student, "/attempts?status=IN_PROGRESS")
    assert in_progress == []
    submitted = await _get(client, student, "/attempts?status=SUBMITTED")
    assert [a["id"] for a in submitted] == [attempt["id"]]
    assert submitted[0]["university"]["name"] == "건국대학교"

    # 1단계: 제출해도 AI 분석·외부 전송 작업이 만들어지지 않음
    assert (await _sql(app, "SELECT count(*) FROM ai_processing_jobs"))[0][0] == 0
    assert (await _sql(app, "SELECT count(*) FROM mock_exam_internal_analyses"))[0][0] == 0

    # 같은 실기고사 재응시 → 새 응시
    retry = await _start(client, student, exam["id"])
    assert retry.status_code == 201
    assert retry.json()["id"] != attempt["id"]


async def test_over_time_limit_still_submits(  # type: ignore[no-untyped-def]
    app,
    client,
    actors,
    catalog,
    storage,
) -> None:
    student = await actors.signup()
    exam = await _group_exam(client, student)
    attempt = (await _start(client, student, exam["id"])).json()
    # 시작 시각을 5시간 전으로 (제한 4시간)
    await _sql(
        app,
        "UPDATE artwork_timer_events SET occurred_at = now() - interval '5 hours' "
        "WHERE artwork_id = :a",
        a=attempt["artwork_id"],
    )
    reopened = await _get(client, student, f"/attempts/{attempt['id']}")
    assert reopened["timer"]["over_time_limit"] is True
    final_stage = (
        reopened
        and (
            await client.get(f"/api/v1/artworks/{attempt['artwork_id']}", headers=student.headers)
        ).json()["stage_plan"][2]
    )
    photo = await _photo(
        client, storage, student, attempt["artwork_id"], stage_id=final_stage["id"]
    )
    assert photo.status_code == 200, photo.text  # 시간 초과여도 업로드 가능
    done = await client.post(
        f"{API}/attempts/{attempt['id']}/submit",
        json={"final_photo_id": photo.json()["id"]},
        headers=student.headers,
    )
    assert done.status_code == 200, done.text
    assert done.json()["over_time_limit"] is True
    assert done.json()["elapsed_seconds"] >= 5 * 3600 - 5


async def test_abandon_and_deleted_artwork(  # type: ignore[no-untyped-def]
    app,
    client,
    actors,
    catalog,
) -> None:
    student = await actors.signup()
    exam = await _group_exam(client, student)
    attempt = (await _start(client, student, exam["id"])).json()

    cancelled = await client.delete(f"{API}/attempts/{attempt['id']}", headers=student.headers)
    assert cancelled.status_code == 204
    gone = await client.get(f"/api/v1/artworks/{attempt['artwork_id']}", headers=student.headers)
    assert gone.status_code == 404
    assert (
        await client.get(f"{API}/attempts/{attempt['id']}", headers=student.headers)
    ).status_code == 404
    assert await _get(client, student, "/attempts") == []

    # 아카이브에서 작품을 지운 진행 중 응시 → 같은 실기고사를 새로 시작할 수 있음
    second = (await _start(client, student, exam["id"])).json()
    deleted = await client.delete(
        f"/api/v1/artworks/{second['artwork_id']}", headers=student.headers
    )
    assert deleted.status_code == 204
    third = await _start(client, student, exam["id"])
    assert third.status_code == 201, third.text
    assert third.json()["id"] not in {attempt["id"], second["id"]}


async def test_submitted_attempt_artwork_in_archive_and_feedback(  # type: ignore[no-untyped-def]
    app,
    client,
    actors,
    catalog,
    storage,
) -> None:
    """모의고사 작품 = 일반 작품: 아카이브 조회·수정·사진 교체/삭제·강사 첨삭·삭제가 그대로
    동작하고, 응시 기록(대학·실기고사·제출 시점 시간)은 작품 수정에 흔들리지 않는다."""
    artworks = "/api/v1/artworks"
    student = await actors.signup()
    exam = await _group_exam(client, student)
    attempt = (await _start(client, student, exam["id"])).json()
    artwork_id = attempt["artwork_id"]
    artwork = (await client.get(f"{artworks}/{artwork_id}", headers=student.headers)).json()
    final_stage = artwork["stage_plan"][2]["id"]
    final = (await _photo(client, storage, student, artwork_id, stage_id=final_stage)).json()
    spare = (await _photo(client, storage, student, artwork_id, stage_id=final_stage)).json()
    done = await client.post(
        f"{API}/attempts/{attempt['id']}/submit",
        json={"final_photo_id": final["id"]},
        headers=student.headers,
    )
    assert done.status_code == 200, done.text

    # 저장·조회: 아카이브 '모의시험' 필터와 전체 목록에 나온다
    for query in ("?work_category=MOCK_EXAM", "?practical_type=BASIC_DESIGN", ""):
        listed = await client.get(f"{artworks}{query}", headers=student.headers)
        assert listed.status_code == 200, listed.text
        assert artwork_id in {a["id"] for a in listed.json()["items"]}, query

    # 수정: 제목·메모·제한 시간을 바꿔도 응시 기록은 응시 당시 값 그대로
    patched = await client.patch(
        f"{artworks}/{artwork_id}",
        json={
            "title": "내가 바꾼 제목",
            "description": "다시 보니 구도가 아쉽다",
            "time_limit_minutes": 60,
        },
        headers=student.headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["title"] == "내가 바꾼 제목"
    record = await _get(client, student, f"/attempts/{attempt['id']}")
    assert record["status"] == "SUBMITTED"
    assert record["time_limit_minutes"] == 240
    assert record["exam"]["id"] == exam["id"]
    assert record["final_photo_id"] == final["id"]

    # 강사 첨삭(텍스트) 기록 → 조회 → 수정 → 삭제
    note = await _note(client, student, artwork_id, stage_id=final_stage)
    notes = await client.get(f"{artworks}/{artwork_id}/feedback-notes", headers=student.headers)
    assert notes.status_code == 200, notes.text
    assert [n["id"] for n in notes.json()] == [note["id"]]
    edited = await client.patch(
        f"/api/v1/feedback-notes/{note['id']}",
        json={
            "version": note["version"],
            "body": "명암 대비를 더 강하게, 주제부 형태를 크게 잡아 보자.",
        },
        headers=student.headers,
    )
    assert edited.status_code == 200, edited.text
    removed = await client.delete(f"/api/v1/feedback-notes/{note['id']}", headers=student.headers)
    assert removed.status_code == 204, removed.text
    notes = await client.get(f"{artworks}/{artwork_id}/feedback-notes", headers=student.headers)
    assert notes.json() == []

    # 사진: 제출하면 작품이 '완성'이라 기존 규칙대로 사진이 잠긴다 → 다시 열면 교체·삭제 가능.
    # 제출한 완성작 사진을 지워도 응시 기록은 남는다
    locked = await client.delete(
        f"{artworks}/{artwork_id}/photos/{spare['id']}", headers=student.headers
    )
    assert locked.status_code == 409
    assert locked.json()["error"]["code"] == "ARTWORK_COMPLETED"
    reopened = await client.post(f"{artworks}/{artwork_id}/reopen", headers=student.headers)
    assert reopened.status_code == 200, reopened.text
    replaced = await _photo(
        client, storage, student, artwork_id, stage_id=final_stage, replaces_photo_id=spare["id"]
    )
    assert replaced.status_code == 200, replaced.text
    spare = replaced.json()
    for photo in (spare, final):
        gone = await client.delete(
            f"{artworks}/{artwork_id}/photos/{photo['id']}", headers=student.headers
        )
        assert gone.status_code == 204, gone.text
    record = await _get(client, student, f"/attempts/{attempt['id']}")
    assert record["status"] == "SUBMITTED"
    assert [a["id"] for a in await _get(client, student, "/attempts")] == [attempt["id"]]

    # 삭제: 아카이브에서 작품을 지우면(기존 방식대로 작품은 소프트 삭제) 응시 기록도 학생 화면에서
    # 사라진다. 응시 행은 지운 작품에 묶인 채 남아 작품이 영구 삭제될 때 CASCADE로 함께 지워진다
    deleted = await client.delete(f"{artworks}/{artwork_id}", headers=student.headers)
    assert deleted.status_code == 204, deleted.text
    assert (
        await client.get(f"{API}/attempts/{attempt['id']}", headers=student.headers)
    ).status_code == 404
    assert await _get(client, student, "/attempts") == []
    rows = await _sql(
        app,
        "SELECT a.deleted_at IS NOT NULL FROM mock_exam_attempts m "
        "JOIN artworks a ON a.id = m.artwork_id WHERE m.id = :id",
        id=attempt["id"],
    )
    assert rows == [(True,)]
    await _sql(app, "DELETE FROM artworks WHERE id = :id", id=artwork_id)
    assert (await _sql(app, "SELECT count(*) FROM mock_exam_attempts"))[0][0] == 0


async def test_other_student_cannot_access(  # type: ignore[no-untyped-def]
    client,
    actors,
    catalog,
    storage,
) -> None:
    owner = await actors.signup()
    other = await actors.signup()
    exam = await _group_exam(client, owner)
    attempt = (await _start(client, owner, exam["id"])).json()
    base = f"{API}/attempts/{attempt['id']}"
    assert (await client.get(base, headers=other.headers)).status_code == 404
    assert (await client.delete(base, headers=other.headers)).status_code == 404
    submit = await client.post(
        f"{base}/submit", json={"final_photo_id": str(uuid.uuid4())}, headers=other.headers
    )
    assert submit.status_code == 404
    artwork = await client.get(f"/api/v1/artworks/{attempt['artwork_id']}", headers=other.headers)
    assert artwork.status_code == 404
    upload = await _photo(client, storage, other, attempt["artwork_id"])
    assert upload.status_code == 404
    assert await _get(client, other, "/attempts") == []


async def test_feedback_hidden_until_published_and_enabled(  # type: ignore[no-untyped-def]
    app,
    client,
    actors,
    catalog,
    storage,
) -> None:
    """공개된 피드백 행이 있어도 1단계(분석 꺼짐)에서는 학생에게 보이지 않는다."""
    student = await actors.signup()
    exam = await _group_exam(client, student)
    attempt = (await _start(client, student, exam["id"])).json()
    stages = (
        await client.get(f"/api/v1/artworks/{attempt['artwork_id']}", headers=student.headers)
    ).json()["stage_plan"]
    photo = await _photo(client, storage, student, attempt["artwork_id"], stage_id=stages[2]["id"])
    await client.post(
        f"{API}/attempts/{attempt['id']}/submit",
        json={"final_photo_id": photo.json()["id"]},
        headers=student.headers,
    )
    await _sql(
        app,
        "INSERT INTO mock_exam_feedbacks (id, attempt_id, common_traits, similarities, "
        "differences, suggestions, status, published_at) VALUES (gen_random_uuid(), :a, "
        "'c', 's', 'd', 'g', 'PUBLISHED', now())",
        a=attempt["id"],
    )
    detail = await _get(client, student, f"/attempts/{attempt['id']}")
    assert detail["feedback"] is None
    assert detail["comparison"]["enabled"] is False
    assert detail["comparison"]["status"] == "PREPARING"


# ============================================================================ 분리·권한 (구조)


async def test_new_tables_rls_enabled_without_policies(app, client) -> None:  # type: ignore[no-untyped-def]
    """0018의 16개 표: RLS 켜짐 + 정책 없음 → Supabase anon/authenticated 키로 직접 읽기·쓰기 불가.
    접근은 백엔드(서비스 권한)와 그 위의 API 권한 검사로만 한다."""
    import ast

    source = next((DATA.parents[1] / "alembic" / "versions").glob("*_0018_*.py"))
    tree = ast.parse(source.read_text(encoding="utf-8"))
    tables = next(
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "NEW_TABLES"
    )
    assert len(tables) == 16
    rows = await _sql(
        app,
        "SELECT relname, relrowsecurity FROM pg_class "
        "WHERE relname = ANY(:t) AND relkind = 'r' AND relnamespace = 'public'::regnamespace",
        t=tables,
    )
    assert dict(rows) == dict.fromkeys(tables, True)
    policies = await _sql(
        app, "SELECT tablename FROM pg_policies WHERE tablename = ANY(:t)", t=tables
    )
    assert policies == []


def _schema_props(schema: object, components: dict, seen: set[str]) -> set[str]:
    if isinstance(schema, list):
        return {k for s in schema for k in _schema_props(s, components, seen)}
    if not isinstance(schema, dict):
        return set()
    if ref := schema.get("$ref"):
        name = ref.rsplit("/", 1)[-1]
        if name in seen:
            return set()
        seen.add(name)
        return _schema_props(components[name], components, seen)
    props = set(schema.get("properties", {}))
    return props | {k for v in schema.values() for k in _schema_props(v, components, seen)}


async def test_student_api_schemas_have_no_internal_fields(client) -> None:  # type: ignore[no-untyped-def]
    """학생용 /mock-exams 응답 스키마 어디에도 정량 지표·점수·합격작 상세 필드가 없다.
    내부 값은 /admin/mock-exams (ADMIN 전용)에서만 나온다."""
    spec = (await client.get("/openapi.json")).json()
    components = spec["components"]["schemas"]
    student_paths = [p for p in spec["paths"] if p.startswith("/api/v1/mock-exams")]
    admin_paths = [p for p in spec["paths"] if p.startswith("/api/v1/admin/mock-exams")]
    assert student_paths and admin_paths
    for path in student_paths:
        for op in spec["paths"][path].values():
            for code, response in op.get("responses", {}).items():
                if not code.startswith("2"):
                    continue
                leaked = _schema_props(response, components, set()) & INTERNAL_KEYS
                assert not leaked, f"{path} {code}: {leaked}"
    admin_props = _schema_props(
        spec["paths"][admin_paths[0]]["get"]["responses"]["200"], components, set()
    )
    assert {"accepted_work_count", "metric_distribution", "frequency"} <= admin_props


async def test_real_data_template_replaces_demo(  # type: ignore[no-untyped-def]
    app,
    client,
    actors,
    catalog,
    storage,
) -> None:
    """실제 데이터(템플릿을 채운 JSON)를 가져오면 건국대 임시 단위는 숨겨지고 실제 단위가 보인다.
    임시 문제로 이미 응시한 기록은 학생 기록에 그대로 남는다. 다시 가져와도 중복이 생기지 않는다."""
    from tests.test_mock_exam_validate import filled_catalog

    student = await actors.signup()
    demo_exam = await _group_exam(client, student)
    old = (await _start(client, student, demo_exam["id"])).json()

    real = filled_catalog()
    for _ in range(2):
        async with app.state.database.session_factory() as session:
            await import_catalog(session, real)
            await session.commit()

    units = await _konkuk_units(client, student)
    assert set(units) == {"DEPARTMENT", "GROUP"}
    names = {u["name"] for u in (await _get(client, student, "/universities?q=건국"))[0:1]}
    assert names == {"건국대학교"}
    konkuk = (await _get(client, student, "/universities?q=건국"))[0]
    assert konkuk["data_status"] == "VERIFIED"
    detail = await _get(client, student, f"/universities/{konkuk['id']}")
    assert [u["name"] for u in detail["units"]] == [
        "커뮤니케이션디자인학과",
        "디자인대학 공동 실기",
    ]
    assert detail["units"][1]["trend"] is None  # DRAFT 경향은 학생에게 안 보임
    exams = await _get(client, student, f"/units/{units['DEPARTMENT']['id']}/practical-exams")
    assert [(e["title"], e["data_status"]) for e in exams] == [("기초디자인 (1교시)", "VERIFIED")]
    exam = await _get(client, student, f"/practical-exams/{exams[0]['id']}")
    assert exam["materials"][0]["image_url"].startswith("https://")
    assert exam["time_limit_minutes"] == 300

    unified = next(
        u for u in await _get(client, student, "/universities") if u["name"] == "예시통합대학교"
    )
    assert unified["selection"] == "UNIFIED"

    # 숨긴 임시 문제: 새로 시작은 못 하지만 이미 한 응시 기록은 남음
    assert (await _start(client, student, demo_exam["id"])).status_code == 404
    record = await _get(client, student, f"/attempts/{old['id']}")
    assert record["exam"]["id"] == demo_exam["id"]
    counts = await _sql(
        app, "SELECT count(*) FROM exam_units WHERE name = '커뮤니케이션디자인학과'"
    )
    assert counts[0][0] == 1

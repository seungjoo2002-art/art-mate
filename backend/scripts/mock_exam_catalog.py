"""실기 모의고사 카탈로그 가져오기 (v1.4). 멱등 upsert — 여러 번 실행해도 중복이 생기지 않는다.

    uv run python -m scripts.mock_exam_catalog data/mock_exam/universities.json
    uv run python -m scripts.mock_exam_catalog data/mock_exam/demo.json --dry-run
    uv run python -m scripts.mock_exam_catalog data/mock_exam/test_only.json   # 개발·테스트 DB만

가져오기 전에 형식을 검사한다 (오류가 있으면 DB에 쓰지 않음, 단독 실행: scripts.mock_exam_validate).
slug가 `test-`로 시작하는 대학은 테스트 전용이다. APP_ENV가 staging/production이면 가져오지 않는다
(서비스도 그 환경에서는 숨긴다).

JSON 형식 (모든 키 선택, 없는 키는 기존 값 유지):

    {"universities": [{
        "slug": "konkuk", "name": "건국대학교", "campus": null, "logo_url": null,
        "logo_source": null, "data_status": "VERIFIED", "source_note": "2026 모집요강",
        "sort_order": 1, "is_active": true,
        "trend": {"tags": [...], "summary": "...", "status": "PUBLISHED"},   # 대학 전체 경향
        "units": [{
            "name": "...", "kind": "DEPARTMENT|GROUP|COLLEGE|UNIFIED", "description": null,
            "data_status": "...", "sort_order": 1, "is_active": true,
            "departments": ["학과명", {"name": "학과명", "first_year": 2025, "last_year": null}],
            "trend": {...},                                                      # 단위 경향
            "exams": [{
                "admission_year": 2026, "track": "EARLY|REGULAR", "title": "1교시",
                "practical_type": "BASIC_DESIGN", "prompt_text": "...", "topic": "...",
                "materials_text": "...", "conditions": "...", "time_limit_minutes": 240,
                "allowed_materials": "...", "paper_size": "2절", "problem_image_url": "...",
                "data_status": "VERIFIED", "source_note": "...", "is_active": true,
                "materials": [{"image_url": "...", "caption": "...", "source_note": "..."}]
            }]
        }]
    }]}

키: 대학 slug / 단위 (대학, name) / 학과 (대학, name) / 실기고사 (단위, 학년도, 전형, title).
삭제는 하지 않는다 (숨기려면 is_active=false). 대상 DB는 DATABASE_URL — 운영 DB에 넣기 전에
개발 DB와 --dry-run으로 확인한다. 합격작 이미지는 이 스크립트로 넣지 않는다 (분석 단계에서 별도).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import timezone as clock
from app.models.enums import (
    AdmissionTrack,
    CatalogDataStatus,
    DepartmentMappingStatus,
    ExamDataPurpose,
    MockExamUnitKind,
    PracticalType,
    PublicationStatus,
)
from app.models.mock_exam import (
    Department,
    ExamUnit,
    ExamUnitDepartment,
    PracticalExam,
    PracticalExamMaterial,
    TrendSummary,
    University,
)
from app.services.mock_exams import TEST_ONLY_SLUG_PREFIX
from scripts.mock_exam_validate import validate_catalog

UNIVERSITY_FIELDS = ("name", "campus", "logo_url", "logo_source", "source_note", "sort_order")
UNIT_FIELDS = ("description", "sort_order", "is_active")
EXAM_FIELDS = (
    "source_campus",
    "student_notice",
    "prompt_text",
    "topic",
    "materials_text",
    "conditions",
    "time_limit_minutes",
    "allowed_materials",
    "paper_size",
    "problem_image_url",
    "source_note",
    "sort_order",
    "is_active",
)


def _apply(row: Any, data: dict[str, Any], fields: tuple[str, ...], stats: Counter) -> None:
    for f in fields:
        if f in data and getattr(row, f) != data[f]:
            setattr(row, f, data[f])
            stats["fields_updated"] += 1


def _status(data: dict[str, Any], default: CatalogDataStatus) -> CatalogDataStatus:
    return CatalogDataStatus(data.get("data_status", default))


async def _trend(
    session: AsyncSession,
    university: University,
    unit: ExamUnit | None,
    data: dict[str, Any] | None,
    stats: Counter,
) -> None:
    if not data:
        return
    unit_id = unit.id if unit else None
    row = (
        (
            await session.execute(
                select(TrendSummary)
                .where(
                    TrendSummary.university_id == university.id,
                    TrendSummary.unit_id.is_(None)
                    if unit_id is None
                    else TrendSummary.unit_id == unit_id,
                    TrendSummary.department_id.is_(None),
                    # 분석으로 만든 경향(analysis_id 있음)은 JSON 가져오기로 덮어쓰지 않는다
                    TrendSummary.analysis_id.is_(None),
                )
                .order_by(TrendSummary.created_at.desc())
            )
        )
        .scalars()
        .first()
    )
    if row is None:
        row = TrendSummary(university_id=university.id, unit_id=unit_id, summary="")
        session.add(row)
        stats["trends_created"] += 1
    row.tags = [str(t)[:30] for t in data.get("tags", [])]
    row.summary = str(data["summary"])[:300]
    # v1.5: DEMO(시연용 예시) / 실제 분석 구분, 근거 안내
    if "data_status" in data:
        row.data_status = CatalogDataStatus(data["data_status"])
    if "basis_note" in data:
        row.basis_note = data["basis_note"]
    row.status = PublicationStatus(data.get("status", PublicationStatus.DRAFT))
    if row.status == PublicationStatus.PUBLISHED and row.published_at is None:
        row.published_at = clock.utc_now()


def test_only_slugs(doc: dict[str, Any]) -> list[str]:
    universities = doc.get("universities", [])
    return [u["slug"] for u in universities if u["slug"].startswith(TEST_ONLY_SLUG_PREFIX)]


async def _department_exists(
    session: AsyncSession, university: University, d: dict[str, Any]
) -> bool:
    found = await session.scalar(
        select(Department.id).where(
            Department.university_id == university.id, Department.name == d["name"]
        )
    )
    return found is not None


async def _department(
    session: AsyncSession,
    university: University,
    d: dict[str, Any],
    default_status: CatalogDataStatus,
    stats: Counter,
) -> Department:
    dept = (
        await session.execute(
            select(Department).where(
                Department.university_id == university.id, Department.name == d["name"]
            )
        )
    ).scalar_one_or_none()
    if dept is None:
        dept = Department(
            university_id=university.id,
            name=d["name"],
            data_status=_status(d, default_status),
        )
        session.add(dept)
        stats["departments_created"] += 1
    if "sort_order" in d:
        dept.sort_order = int(d["sort_order"])
    if "is_active" in d:
        dept.is_active = bool(d["is_active"])
    await session.flush()
    return dept


async def import_catalog(session: AsyncSession, doc: dict[str, Any]) -> Counter:
    """JSON 문서를 DB에 반영한다 (커밋은 호출한 쪽). 반환: 만든·바꾼 개수."""
    stats: Counter = Counter()
    for u in doc.get("universities", []):
        university = (
            await session.execute(select(University).where(University.slug == u["slug"]))
        ).scalar_one_or_none()
        if university is None:
            if "name" not in u:
                raise ValueError(f"unknown university slug without name: {u['slug']}")
            university = University(
                slug=u["slug"], name=u["name"], data_status=_status(u, CatalogDataStatus.UNVERIFIED)
            )
            session.add(university)
            stats["universities_created"] += 1
        elif "data_status" in u:
            university.data_status = _status(u, university.data_status)
        _apply(university, u, UNIVERSITY_FIELDS, stats)
        if "is_active" in u:
            university.is_active = bool(u["is_active"])
        if university.data_status == CatalogDataStatus.VERIFIED and university.verified_at is None:
            university.verified_at = clock.utc_now()
        await session.flush()
        await _trend(session, university, None, u.get("trend"), stats)

        # v1.5 학과 선택지 (실기 단위와 연결되지 않은 학과도 '준비 중'으로 보여 준다)
        for d in u.get("departments", []):
            d = {"name": d} if isinstance(d, str) else d
            if d.get("is_active") is False and not await _department_exists(session, university, d):
                stats["departments_skipped"] += 1  # 숨기기만 하는 항목인데 그런 학과가 없음
                continue
            await _department(session, university, d, CatalogDataStatus.UNVERIFIED, stats)

        for x in u.get("units", []):
            unit = (
                await session.execute(
                    select(ExamUnit).where(
                        ExamUnit.university_id == university.id, ExamUnit.name == x["name"]
                    )
                )
            ).scalar_one_or_none()
            if unit is None and "kind" not in x:
                # 숨기기만 하는 항목({"name", "is_active": false})인데 단위가 없으면 건너뜀
                if x.get("is_active") is False:
                    stats["units_skipped"] += 1
                    continue
                raise ValueError(f"new unit needs kind: {u['slug']} / {x['name']}")
            if unit is None:
                unit = ExamUnit(
                    university_id=university.id,
                    name=x["name"],
                    kind=MockExamUnitKind(x["kind"]),
                    data_status=_status(x, CatalogDataStatus.UNVERIFIED),
                )
                session.add(unit)
                stats["units_created"] += 1
            else:
                if "kind" in x:
                    unit.kind = MockExamUnitKind(x["kind"])
                if "data_status" in x:
                    unit.data_status = _status(x, unit.data_status)
            _apply(unit, x, UNIT_FIELDS, stats)
            await session.flush()
            await _trend(session, university, unit, x.get("trend"), stats)

            for d in x.get("departments", []):
                d = {"name": d} if isinstance(d, str) else d
                dept = await _department(session, university, d, unit.data_status, stats)
                first = d.get("first_year")
                link = (
                    await session.execute(
                        select(ExamUnitDepartment).where(
                            ExamUnitDepartment.unit_id == unit.id,
                            ExamUnitDepartment.department_id == dept.id,
                            ExamUnitDepartment.first_year.is_(None)
                            if first is None
                            else ExamUnitDepartment.first_year == first,
                        )
                    )
                ).scalar_one_or_none()
                if link is None:
                    session.add(
                        ExamUnitDepartment(
                            unit_id=unit.id,
                            department_id=dept.id,
                            first_year=first,
                            last_year=d.get("last_year"),
                            mapping_status=DepartmentMappingStatus(
                                d.get("mapping_status", DepartmentMappingStatus.OFFICIAL)
                            ),
                            mapping_note=d.get("mapping_note"),
                        )
                    )
                    # 바로 반영: 같은 학과가 다시 나와도 위 조회가 찾게
                    # (first_year NULL끼리는 유니크 제약이 중복을 못 막는다)
                    await session.flush()
                    stats["unit_departments_created"] += 1
                else:
                    link.last_year = d.get("last_year")
                    if "mapping_status" in d:
                        link.mapping_status = DepartmentMappingStatus(d["mapping_status"])
                    if "mapping_note" in d:
                        link.mapping_note = d["mapping_note"]

            for e in x.get("exams", []):
                track = AdmissionTrack(e["track"])
                exam = (
                    await session.execute(
                        select(PracticalExam).where(
                            PracticalExam.unit_id == unit.id,
                            PracticalExam.admission_year == e["admission_year"],
                            PracticalExam.track == track,
                            PracticalExam.title == e["title"],
                        )
                    )
                ).scalar_one_or_none()
                if exam is None:
                    exam = PracticalExam(
                        unit_id=unit.id,
                        admission_year=e["admission_year"],
                        track=track,
                        title=e["title"],
                        data_status=_status(e, CatalogDataStatus.UNVERIFIED),
                    )
                    session.add(exam)
                    stats["exams_created"] += 1
                elif "data_status" in e:
                    exam.data_status = _status(e, exam.data_status)
                if "data_purpose" in e:
                    exam.data_purpose = ExamDataPurpose(e["data_purpose"])
                if "practical_type" in e:
                    exam.practical_type = (
                        PracticalType(e["practical_type"]) if e["practical_type"] else None
                    )
                _apply(exam, e, EXAM_FIELDS, stats)
                if exam.data_status == CatalogDataStatus.VERIFIED and exam.verified_at is None:
                    exam.verified_at = clock.utc_now()
                await session.flush()
                if "materials" in e:
                    existing = {
                        m.position: m
                        for m in (
                            await session.execute(
                                select(PracticalExamMaterial).where(
                                    PracticalExamMaterial.exam_id == exam.id
                                )
                            )
                        ).scalars()
                    }
                    for pos, m in enumerate(e["materials"]):
                        row = existing.pop(pos, None)
                        if row is None:
                            row = PracticalExamMaterial(exam_id=exam.id, position=pos, image_url="")
                            session.add(row)
                            stats["materials_created"] += 1
                        row.image_url = m["image_url"]
                        row.caption = m.get("caption")
                        row.source_note = m.get("source_note")
                    for stale in existing.values():  # 목록에서 빠진 이미지 (순서 기준)
                        await session.delete(stale)
                        stats["materials_removed"] += 1
    await session.flush()
    return stats


async def _main(doc: dict[str, Any], dry_run: bool) -> int:
    from app.core.config import get_settings
    from app.db.session import create_database

    settings = get_settings()
    if settings.is_deployed and (slugs := test_only_slugs(doc)):
        print(
            f"test-only universities refused in APP_ENV={settings.app_env}: {slugs}",
            file=sys.stderr,
        )
        return 3
    database = create_database(settings)
    if database is None:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 2
    try:
        async with database.session_factory() as session:
            stats = await import_catalog(session, doc)
            if dry_run:
                await session.rollback()
            else:
                await session.commit()
    finally:
        await database.dispose()
    print(("[dry-run] " if dry_run else "") + json.dumps(dict(stats), ensure_ascii=False))
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="반영하지 않고 개수만 출력")
    args = parser.parse_args()
    doc = json.loads(args.path.read_text(encoding="utf-8"))
    # 형식 오류가 있으면 DB에 접속하지 않고 멈춘다 (scripts.mock_exam_validate와 같은 검사)
    report = validate_catalog(doc, name=args.path.name)
    for w in report.warnings:
        print(f"[warning] {w}", file=sys.stderr)
    if report.errors:
        for e in report.errors:
            print(f"[error] {e}", file=sys.stderr)
        raise SystemExit(1)
    raise SystemExit(asyncio.run(_main(doc, args.dry_run)))


if __name__ == "__main__":
    main()

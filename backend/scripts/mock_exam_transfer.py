"""합격작 분석 결과 선별 이전 (v1.6): 개발 분석 DB → 대상 DB(운영).

개발 DB 전체를 덮어쓰지 않는다. 한 실기 단위의 아래 행만 옮기고, 대상에 이미 있는 행은 건드리지 않는다
(경향 문구는 새로 넣고 이전 문구는 삭제 대신 HIDDEN으로 바꾼다). 학생·응시·비용 기록은 옮기지 않는다.

- 공통 후보 분류(candidate.<tag>.*, discovery.<tag>) — 실기고사 tag(id 앞 8자)는 대상 DB의 id로 바꾼다
- 합격작 메타데이터(이미지 파일은 옮기지 않음, 원본 비공개 보관 유지)·OpenCV 지표
- 작품별 특징: 지정한 모델·분석 버전만 (다른 모델 결과는 섞지 않음)
- 실기고사 공통 특징(같은 버전), 게시된 경향 분석·문구

    SOURCE_DATABASE_URL=postgresql+asyncpg://...dev  ENV_FILE=.env.production \\
      uv run python -m scripts.mock_exam_transfer --model gpt-6.1-terra --dry-run

대상 카탈로그(대학·단위·실기고사)는 먼저 scripts.mock_exam_catalog로 넣어 둔다.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import uuid
from collections import Counter
from typing import Any

from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import PublicationStatus
from app.models.mock_exam import (
    AcceptedWork,
    AcceptedWorkFeature,
    AcceptedWorkMetrics,
    ArtFeatureTaxonomy,
    ExamCommonFeature,
    ExamUnit,
    PracticalExam,
    TrendAnalysis,
    TrendSummary,
    University,
)
from app.services.mock_exam_analysis import analysis_version, exam_tag

DEFAULT_UNIT = "공통 실기 그룹 (산업·실내·패션·조형예술)"


def remap(value: Any, tags: dict[str, str]) -> Any:
    """문자열·JSON 안의 실기고사 tag를 대상 DB tag로 바꾼다."""
    if isinstance(value, str):
        for a, b in tags.items():
            value = value.replace(f"candidate.{a}.", f"candidate.{b}.").replace(
                f"discovery.{a}", f"discovery.{b}"
            )
        return value
    if isinstance(value, list):
        return [remap(v, tags) for v in value]
    if isinstance(value, dict):
        return {remap(k, tags): remap(v, tags) for k, v in value.items()}
    return value


def clone(obj: Any, tags: dict[str, str], **override: Any) -> Any:
    model = type(obj)
    values = {a.key: remap(getattr(obj, a.key), tags) for a in inspect(model).column_attrs}
    values.update(override)
    return model(**values)


async def _scope(s: AsyncSession, slug: str, unit_name: str) -> tuple[University, ExamUnit]:
    row = (
        await s.execute(
            select(University, ExamUnit)
            .join(ExamUnit, ExamUnit.university_id == University.id)
            .where(University.slug == slug, ExamUnit.name == unit_name)
        )
    ).one_or_none()
    if row is None:
        raise SystemExit(f"단위가 없습니다: {slug} / {unit_name} (카탈로그를 먼저 가져오세요)")
    return row[0], row[1]


async def _exams(s: AsyncSession, unit: ExamUnit) -> dict[tuple, PracticalExam]:
    rows = (
        await s.execute(select(PracticalExam).where(PracticalExam.unit_id == unit.id))
    ).scalars()
    return {(e.admission_year, e.track.value, e.title): e for e in rows}


async def transfer(src: AsyncSession, dst: AsyncSession, args: argparse.Namespace) -> Counter:
    from app.core.config import get_settings

    version = analysis_version(get_settings())
    stats: Counter = Counter()
    s_uni, s_unit = await _scope(src, args.university, args.unit)
    d_uni, d_unit = await _scope(dst, args.university, args.unit)
    s_exams, d_exams = await _exams(src, s_unit), await _exams(dst, d_unit)
    pairs = []
    for key, se in s_exams.items():
        has_works = await src.scalar(select(AcceptedWork.id).where(AcceptedWork.exam_id == se.id))
        if not has_works:
            continue
        if key not in d_exams:
            raise SystemExit(f"대상 DB에 실기고사가 없습니다: {key}")
        pairs.append((se, d_exams[key]))
    tags = {exam_tag(se): exam_tag(de) for se, de in pairs}

    # 1) 공통 후보 분류
    for se, _ in pairs:
        tag = exam_tag(se)
        rows = (
            await src.execute(
                select(ArtFeatureTaxonomy).where(
                    ArtFeatureTaxonomy.key.startswith(f"candidate.{tag}.")
                    | (ArtFeatureTaxonomy.key == f"discovery.{tag}")
                )
            )
        ).scalars()
        for r in rows:
            key = remap(r.key, tags)
            if await dst.scalar(select(ArtFeatureTaxonomy.id).where(ArtFeatureTaxonomy.key == key)):
                stats["taxonomy_skipped"] += 1
                continue
            dst.add(clone(r, tags, id=uuid.uuid4()))
            stats["taxonomy"] += 1
    await dst.flush()

    # 2) 합격작·지표·특징
    work_ids: dict[uuid.UUID, uuid.UUID] = {}
    for se, de in pairs:
        works = (
            (await src.execute(select(AcceptedWork).where(AcceptedWork.exam_id == se.id)))
            .scalars()
            .all()
        )
        for w in works:
            existing = await dst.scalar(
                select(AcceptedWork.id).where(
                    AcceptedWork.exam_id == de.id, AcceptedWork.sha256 == w.sha256
                )
            )
            if existing:
                work_ids[w.id] = existing
                stats["works_skipped"] += 1
            else:
                new_id = w.id if not await dst.get(AcceptedWork, w.id) else uuid.uuid4()
                dst.add(clone(w, tags, id=new_id, exam_id=de.id))
                work_ids[w.id] = new_id
                stats["works"] += 1
        await dst.flush()
        for w in works:
            target = work_ids[w.id]
            for m in (
                await src.execute(
                    select(AcceptedWorkMetrics).where(AcceptedWorkMetrics.accepted_work_id == w.id)
                )
            ).scalars():
                if await dst.scalar(
                    select(AcceptedWorkMetrics.id).where(
                        AcceptedWorkMetrics.accepted_work_id == target,
                        AcceptedWorkMetrics.metrics_version == m.metrics_version,
                    )
                ):
                    stats["metrics_skipped"] += 1
                    continue
                dst.add(clone(m, tags, id=uuid.uuid4(), accepted_work_id=target))
                stats["metrics"] += 1
            if await dst.scalar(
                select(AcceptedWorkFeature.id).where(
                    AcceptedWorkFeature.accepted_work_id == target,
                    AcceptedWorkFeature.analysis_version == version,
                    AcceptedWorkFeature.model == args.model,
                )
            ):
                stats["features_skipped_works"] += 1
                continue
            for f in (
                await src.execute(
                    select(AcceptedWorkFeature).where(
                        AcceptedWorkFeature.accepted_work_id == w.id,
                        AcceptedWorkFeature.analysis_version == version,
                        AcceptedWorkFeature.model == args.model,
                    )
                )
            ).scalars():
                dst.add(clone(f, tags, id=uuid.uuid4(), accepted_work_id=target))
                stats["features"] += 1
        await dst.flush()

    # 3) 실기고사 공통 특징 (같은 버전 행은 이번 모델 결과로 교체 — 대상에는 이전 결과가 없어야 정상)
    for se, de in pairs:
        rows = (
            (
                await src.execute(
                    select(ExamCommonFeature).where(
                        ExamCommonFeature.exam_id == se.id,
                        ExamCommonFeature.analysis_version == version,
                    )
                )
            )
            .scalars()
            .all()
        )
        models = {r.model for r in rows}
        if models != {args.model}:
            raise SystemExit(f"공통 특징 모델이 {args.model}만이 아닙니다: {models}")
        old = (
            (
                await dst.execute(
                    select(ExamCommonFeature).where(
                        ExamCommonFeature.exam_id == de.id,
                        ExamCommonFeature.analysis_version == version,
                    )
                )
            )
            .scalars()
            .all()
        )
        for o in old:
            await dst.delete(o)
            stats["common_replaced"] += 1
        await dst.flush()
        for r in rows:
            dst.add(
                clone(
                    r,
                    tags,
                    id=uuid.uuid4(),
                    exam_id=de.id,
                    observed_work_ids=[work_ids.get(i, i) for i in r.observed_work_ids],
                )
            )
            stats["common"] += 1
    await dst.flush()

    # 4) 게시된 경향 (단위·대학 범위)
    for s_unit_id, d_unit_id in ((s_unit.id, d_unit.id), (None, None)):
        summary = (
            await src.execute(
                select(TrendSummary)
                .where(
                    TrendSummary.university_id == s_uni.id,
                    TrendSummary.unit_id.is_(None)
                    if s_unit_id is None
                    else TrendSummary.unit_id == s_unit_id,
                    TrendSummary.department_id.is_(None),
                    TrendSummary.status == PublicationStatus.PUBLISHED,
                    TrendSummary.analysis_id.is_not(None),
                )
                .order_by(TrendSummary.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if summary is None:
            continue
        analysis = await src.get(TrendAnalysis, summary.analysis_id)
        assert analysis is not None
        if analysis.analysis_version != version:
            raise SystemExit(f"경향 분석 버전이 다릅니다: {analysis.analysis_version}")
        d_analysis = await dst.get(TrendAnalysis, analysis.id)
        if d_analysis is None:
            stats_json = remap(analysis.stats, tags)
            dst.add(
                clone(
                    analysis,
                    tags,
                    university_id=d_uni.id,
                    unit_id=d_unit.id,
                    stats=stats_json,
                )
            )
            stats["trend_analysis"] += 1
            await dst.flush()
        if await dst.get(TrendSummary, summary.id):
            stats["trend_summary_skipped"] += 1
            continue
        for o in (
            await dst.execute(
                select(TrendSummary).where(
                    TrendSummary.university_id == d_uni.id,
                    TrendSummary.unit_id.is_(None)
                    if d_unit_id is None
                    else TrendSummary.unit_id == d_unit_id,
                    TrendSummary.department_id.is_(None),
                    TrendSummary.status != PublicationStatus.HIDDEN,
                )
            )
        ).scalars():
            o.status = PublicationStatus.HIDDEN
            stats["trend_hidden"] += 1
        dst.add(clone(summary, tags, university_id=d_uni.id, unit_id=d_unit_id))
        stats["trend_summary"] += 1
    await dst.flush()
    return stats


async def _main(args: argparse.Namespace) -> int:
    from app.core.config import Settings, get_settings
    from app.db.session import create_database

    source_url = os.environ.get("SOURCE_DATABASE_URL")
    if not source_url:
        print("SOURCE_DATABASE_URL is not set", file=sys.stderr)
        return 2
    target_settings = get_settings()
    source_settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="development",
        database_url=source_url,
    )
    src_db, dst_db = create_database(source_settings), create_database(target_settings)
    if src_db is None or dst_db is None:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 2
    print(f"대상 APP_ENV={target_settings.app_env}, 모델={args.model}")
    try:
        async with src_db.session_factory() as src, dst_db.session_factory() as dst:
            stats = await transfer(src, dst, args)
            if args.dry_run:
                await dst.rollback()
            else:
                await dst.commit()
    finally:
        await src_db.dispose()
        await dst_db.dispose()
    print(("[dry-run] " if args.dry_run else "") + str(dict(sorted(stats.items()))))
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--university", default="konkuk")
    parser.add_argument("--unit", default=DEFAULT_UNIT)
    parser.add_argument(
        "--model", required=True, help="옮길 작품별 특징의 모델 (예: gpt-6.1-terra)"
    )
    parser.add_argument("--dry-run", action="store_true")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(asyncio.run(_main(parser.parse_args())))


if __name__ == "__main__":
    main()

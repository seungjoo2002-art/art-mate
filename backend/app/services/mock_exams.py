"""실기 모의고사 (v1.4, 1단계).

카탈로그 조회(대학 → 실기 단위 → 학년도·수시정시·실기 문제)와 학생 응시(시작 → 단계 사진 → 완성작
제출)를 담당한다.

원칙
- 학생 응답은 `app.schemas.mock_exams`의 학생용 스키마로만 만든다. 이 모듈의 학생용 메서드는
  내부 분석 표(accepted_work_metrics·accepted_work_features·exam_common_features·trend_analyses·
  mock_exam_internal_analyses)를 **읽지 않는다**. 합격작은 "있는지(bool)"만 확인한다.
- 응시 1회 = 작품(artworks, work_category=MOCK_EXAM) 1개. 단계 사진 업로드·교체·삭제·확대,
  타이머(시작 시각 기준 복원·일시정지), 아카이브·강사 첨삭은 기존 작품 기능을 그대로 쓴다.
- 1단계에서는 합격작 비교 분석·외부 AI 호출이 없다. 제출해도 분석 요청을 만들지 않는다.
- DEMO(시연용 임시) 데이터는 설정 `MOCK_EXAM_SHOW_DEMO`가 꺼지면 학생에게 보이지 않는다.
- 테스트 전용 대학(slug가 `test-`로 시작, 예: 가상의 ART MATE 테스트대학교)은 APP_ENV가
  development/test일 때만 보인다 (staging/production에서는 DB에 있어도 숨김).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import Select, func, select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import timezone as clock
from app.core.config import Settings
from app.core.exceptions import (
    ConflictError,
    ErrorCode,
    NotFoundError,
    RateLimitedError,
    StorageNotConfiguredError,
    StorageUnavailableError,
    UnprocessableError,
)
from app.integrations.supabase.storage import StorageClient, StorageError
from app.models.ai_feedback import AiProcessingConsent, AiProcessingJob
from app.models.artwork import Artwork, ArtworkPhoto, ArtworkStageDef
from app.models.enums import (
    ADMISSION_TRACK_LABELS,
    PRACTICAL_TYPE_LABELS,
    AcceptedWorkStatus,
    AdmissionTrack,
    AiConsentPurpose,
    AiJobStatus,
    AiJobType,
    AnalysisRunStatus,
    ArtworkStage,
    ArtworkWorkCategory,
    CatalogDataStatus,
    DepartmentMappingStatus,
    MockExamAttemptStatus,
    MockExamUnitKind,
    PhotoStatus,
    PublicationStatus,
    TimerEventType,
    TimerState,
)
from app.models.mock_exam import (
    AcceptedWork,
    Department,
    ExamCommonFeature,
    ExamUnit,
    ExamUnitDepartment,
    MockExamAiCall,
    MockExamAttempt,
    MockExamFeedback,
    MockExamInternalAnalysis,
    PracticalExam,
    PracticalExamMaterial,
    TrendSummary,
    University,
)
from app.models.profile import Profile
from app.schemas.artworks import ArtworkCreate, StageSpecIn, TimerEventCreate
from app.schemas.mock_exams import (
    AdminAcceptedWork,
    AdminAiUsage,
    AdminAnalysisOverview,
    AdminCommonFeature,
    AdminExamAnalysis,
    AdminExamInternal,
    ArtworkMockExam,
    AttemptDetail,
    AttemptSummary,
    ComparisonState,
    DepartmentChoice,
    FeedbackSections,
    FeedbackText,
    MaterialImage,
    MockExamUnitRead,
    Offering,
    PracticalExamCard,
    PracticalExamDetail,
    SelectedDepartment,
    TrendText,
    UnitBrief,
    UniversityBrief,
    UniversityCard,
    UniversityDetail,
    UniversitySelection,
)
from app.services import ai_consent_policy as consent_policy
from app.services.artwork_timer import ArtworkTimerService
from app.services.artworks import ArtworkService
from app.services.mock_exam_analysis import analysis_version, monthly_spent, reference_ready
from app.services.mock_exam_feedback_view import build_sections

# 모의고사 작품의 제작 단계: 스케치·중간은 선택, 완성(마지막 단계 = 예전 FINAL)은 제출에 필수
ATTEMPT_STAGES = ("스케치", "중간", "완성")
SEARCH_MAX = 50


@dataclass(frozen=True)
class _ExamRow:
    exam: PracticalExam
    unit: ExamUnit
    university: University


def _brief(u: University) -> UniversityBrief:
    return UniversityBrief(id=u.id, slug=u.slug, name=u.name, campus=u.campus, logo_url=u.logo_url)


def _trend(t: TrendSummary | None) -> TrendText | None:
    if t is None:
        return None
    return TrendText(
        tags=list(t.tags or []),
        summary=t.summary,
        is_demo=t.data_status == CatalogDataStatus.DEMO,
        basis=t.basis_note,
    )


def _covers(link: ExamUnitDepartment, year: int) -> bool:
    return (link.first_year is None or link.first_year <= year) and (
        link.last_year is None or link.last_year >= year
    )


def _like_escape(q: str) -> str:
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


TEST_ONLY_SLUG_PREFIX = "test-"


class MockExamService:
    def __init__(
        self, session: AsyncSession, settings: Settings, storage: StorageClient | None = None
    ) -> None:
        self.session = session
        self.settings = settings
        self.storage = storage

    # ------------------------------------------------------------------ 공통 필터

    def _visible(self, status_col):  # type: ignore[no-untyped-def]
        """DEMO 숨김 설정이면 DEMO 행 제외."""
        if self.settings.mock_exam_show_demo:
            return true()
        return status_col != CatalogDataStatus.DEMO

    def _university_visible(self):  # type: ignore[no-untyped-def]
        """활성 + DEMO 숨김 설정 + 테스트 전용 대학(test-…)은 테스트 환경에서만."""
        cond = University.is_active & self._visible(University.data_status)
        if not self.settings.mock_exam_show_test_catalog:
            cond = cond & ~University.slug.startswith(TEST_ONLY_SLUG_PREFIX, autoescape=True)
        return cond

    def _exam_query(self) -> Select[tuple[PracticalExam, ExamUnit, University]]:
        return (
            select(PracticalExam, ExamUnit, University)
            .join(ExamUnit, ExamUnit.id == PracticalExam.unit_id)
            .join(University, University.id == ExamUnit.university_id)
            .where(
                PracticalExam.is_active,
                ExamUnit.is_active,
                self._university_visible(),
                self._visible(PracticalExam.data_status),
                self._visible(ExamUnit.data_status),
            )
        )

    async def _published_trends(
        self, university_ids: list[uuid.UUID]
    ) -> dict[tuple[uuid.UUID, uuid.UUID | None, uuid.UUID | None], TrendSummary]:
        """공개된 경향 요약 (범위별 최신 1개)."""
        if not university_ids:
            return {}
        rows = (
            await self.session.execute(
                select(TrendSummary)
                .where(
                    TrendSummary.university_id.in_(university_ids),
                    TrendSummary.status == PublicationStatus.PUBLISHED,
                    self._visible(TrendSummary.data_status),
                )
                .order_by(TrendSummary.published_at.desc().nullslast(), TrendSummary.created_at)
            )
        ).scalars()
        out: dict[tuple[uuid.UUID, uuid.UUID | None, uuid.UUID | None], TrendSummary] = {}
        for t in rows:
            out.setdefault((t.university_id, t.unit_id, t.department_id), t)
        return out

    async def _units(self, university_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[ExamUnit]]:
        if not university_ids:
            return {}
        rows = (
            await self.session.execute(
                select(ExamUnit)
                .where(
                    ExamUnit.university_id.in_(university_ids),
                    ExamUnit.is_active,
                    self._visible(ExamUnit.data_status),
                )
                .order_by(ExamUnit.sort_order, ExamUnit.name)
            )
        ).scalars()
        out: dict[uuid.UUID, list[ExamUnit]] = defaultdict(list)
        for unit in rows:
            out[unit.university_id].append(unit)
        return out

    async def _exam_counts(self, unit_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        if not unit_ids:
            return {}
        rows = await self.session.execute(
            select(PracticalExam.unit_id, func.count())
            .where(
                PracticalExam.unit_id.in_(unit_ids),
                PracticalExam.is_active,
                self._visible(PracticalExam.data_status),
            )
            .group_by(PracticalExam.unit_id)
        )
        return {unit_id: count for unit_id, count in rows.all()}

    async def _departments(
        self, unit_ids: list[uuid.UUID], year: int | None = None
    ) -> dict[uuid.UUID, list[str]]:
        """실기 단위별 학과 이름. year가 있으면 그 학년도에 적용되는 매핑만."""
        if not unit_ids:
            return {}
        stmt = (
            select(ExamUnitDepartment.unit_id, Department.name)
            .join(Department, Department.id == ExamUnitDepartment.department_id)
            .where(
                ExamUnitDepartment.unit_id.in_(unit_ids),
                Department.is_active,
                self._visible(Department.data_status),
            )
            .order_by(Department.name)
        )
        if year is not None:
            stmt = stmt.where(
                (ExamUnitDepartment.first_year.is_(None)) | (ExamUnitDepartment.first_year <= year),
                (ExamUnitDepartment.last_year.is_(None)) | (ExamUnitDepartment.last_year >= year),
            )
        out: dict[uuid.UUID, list[str]] = defaultdict(list)
        for unit_id, name in (await self.session.execute(stmt)).all():
            if name not in out[unit_id]:
                out[unit_id].append(name)
        return out

    async def _has_accepted(self, exam_ids: list[uuid.UUID]) -> set[uuid.UUID]:
        """합격작이 1장 이상 있는 실기고사 (학생에게는 여부만)."""
        if not exam_ids:
            return set()
        rows = await self.session.execute(
            select(AcceptedWork.exam_id)
            .where(
                AcceptedWork.exam_id.in_(exam_ids),
                AcceptedWork.status == AcceptedWorkStatus.ACTIVE,
                self._visible(AcceptedWork.data_status),
            )
            .distinct()
        )
        return set(rows.scalars())

    # ------------------------------------------------------------------ 카탈로그: 대학

    def _card(
        self,
        u: University,
        units: list[ExamUnit],
        counts: dict[uuid.UUID, int],
        trends: dict,
    ) -> UniversityCard:
        unified = len(units) == 1 and units[0].kind == MockExamUnitKind.UNIFIED
        uni_trend = trends.get((u.id, None, None))
        if uni_trend is None and unified:
            uni_trend = trends.get((u.id, units[0].id, None))
        unit_trends = any(
            key[0] == u.id and (key[1] is not None or key[2] is not None) for key in trends
        )
        return UniversityCard(
            **_brief(u).model_dump(),
            data_status=u.data_status,
            selection="UNIFIED" if unified else "UNITS",
            trend=_trend(uni_trend),
            unit_trends_available=unit_trends and not unified,
            exam_data="AVAILABLE" if any(counts.get(x.id) for x in units) else "PREPARING",
        )

    async def list_universities(self, q: str | None) -> list[UniversityCard]:
        stmt = (
            select(University)
            .where(self._university_visible())
            .order_by(University.sort_order, University.name)
        )
        if q and q.strip():
            # 공백을 무시하고 찾음 ("건국 대" → 건국대학교)
            needle = _like_escape("".join(q.split())[:SEARCH_MAX])
            stmt = stmt.where(
                func.replace(University.name, " ", "").ilike(f"%{needle}%", escape="\\")
                | func.replace(func.coalesce(University.campus, ""), " ", "").ilike(
                    f"%{needle}%", escape="\\"
                )
            )
        # 가나다순은 Python에서 고정한다 (DB 콜레이션에 따라 한글 정렬이 달라짐).
        # 완성형 한글 음절의 유니코드 순서 = 가나다순
        universities = sorted(
            (await self.session.execute(stmt)).scalars(), key=lambda u: (u.sort_order, u.name)
        )
        ids = [u.id for u in universities]
        units = await self._units(ids)
        counts = await self._exam_counts([x.id for us in units.values() for x in us])
        trends = await self._published_trends(ids)
        return [self._card(u, units.get(u.id, []), counts, trends) for u in universities]

    async def _university(self, university_id: uuid.UUID) -> University:
        u = (
            await self.session.execute(
                select(University).where(
                    University.id == university_id,
                    self._university_visible(),
                )
            )
        ).scalar_one_or_none()
        if u is None:
            raise NotFoundError("University not found")
        return u

    async def get_university(self, university_id: uuid.UUID) -> UniversityDetail:
        u = await self._university(university_id)
        units = (await self._units([u.id])).get(u.id, [])
        unit_ids = [x.id for x in units]
        counts = await self._exam_counts(unit_ids)
        trends = await self._published_trends([u.id])
        departments = await self._departments(unit_ids)
        card = self._card(u, units, counts, trends)
        return UniversityDetail(
            **card.model_dump(),
            units=[
                MockExamUnitRead(
                    id=x.id,
                    kind=x.kind,
                    name=x.name,
                    description=x.description,
                    departments=departments.get(x.id, []),
                    data_status=x.data_status,
                    trend=_trend(trends.get((u.id, x.id, None))),
                    exam_count=counts.get(x.id, 0),
                )
                for x in units
            ],
        )

    # ------------------------------------------------------------------ 카탈로그: 실기고사

    @staticmethod
    def _exam_card(e: PracticalExam, has_accepted: bool) -> PracticalExamCard:
        return PracticalExamCard(
            id=e.id,
            unit_id=e.unit_id,
            admission_year=e.admission_year,
            track=e.track,
            track_label=ADMISSION_TRACK_LABELS[e.track],
            practical_type=e.practical_type,
            practical_type_label=PRACTICAL_TYPE_LABELS.get(e.practical_type)
            if e.practical_type
            else None,
            title=e.title,
            topic=e.topic,
            materials_text=e.materials_text,
            problem_image_url=e.problem_image_url,
            time_limit_minutes=e.time_limit_minutes,
            has_accepted_works=has_accepted,
            data_status=e.data_status,
            student_notice=e.student_notice,
        )

    async def list_unit_exams(self, unit_id: uuid.UUID) -> list[PracticalExamCard]:
        unit = (
            await self.session.execute(
                select(ExamUnit)
                .join(University, University.id == ExamUnit.university_id)
                .where(
                    ExamUnit.id == unit_id,
                    ExamUnit.is_active,
                    self._university_visible(),
                    self._visible(ExamUnit.data_status),
                )
            )
        ).scalar_one_or_none()
        if unit is None:
            raise NotFoundError("Exam unit not found")
        exams = list(
            (
                await self.session.execute(
                    select(PracticalExam)
                    .where(
                        PracticalExam.unit_id == unit.id,
                        PracticalExam.is_active,
                        self._visible(PracticalExam.data_status),
                    )
                    .order_by(
                        PracticalExam.admission_year.desc(),
                        PracticalExam.track,
                        PracticalExam.sort_order,
                        PracticalExam.title,
                    )
                )
            ).scalars()
        )
        accepted = await self._has_accepted([e.id for e in exams])
        return [self._exam_card(e, e.id in accepted) for e in exams]

    async def _exam_row(self, exam_id: uuid.UUID) -> _ExamRow:
        row = (
            await self.session.execute(self._exam_query().where(PracticalExam.id == exam_id))
        ).first()
        if row is None:
            raise NotFoundError("Practical exam not found")
        return _ExamRow(*row)

    async def _department_link(
        self, exam: PracticalExam, department_id: uuid.UUID
    ) -> tuple[Department, ExamUnitDepartment]:
        """그 학년도에 이 실기고사의 실기 단위와 연결된 학과인지 확인."""
        rows = (
            await self.session.execute(
                select(Department, ExamUnitDepartment)
                .join(ExamUnitDepartment, ExamUnitDepartment.department_id == Department.id)
                .where(
                    Department.id == department_id,
                    Department.is_active,
                    ExamUnitDepartment.unit_id == exam.unit_id,
                )
            )
        ).all()
        for dept, link in rows:
            if _covers(link, exam.admission_year):
                return dept, link
        raise UnprocessableError(
            "The department is not linked to this exam for that year",
            code=ErrorCode.MOCK_EXAM_DEPARTMENT_INVALID,
        )

    async def _exam_detail(
        self, r: _ExamRow, department_id: uuid.UUID | None = None
    ) -> PracticalExamDetail:
        materials = (
            await self.session.execute(
                select(PracticalExamMaterial)
                .where(PracticalExamMaterial.exam_id == r.exam.id)
                .order_by(PracticalExamMaterial.position)
            )
        ).scalars()
        departments = await self._departments([r.unit.id], r.exam.admission_year)
        accepted = await self._has_accepted([r.exam.id])
        card = self._exam_card(r.exam, r.exam.id in accepted)
        return PracticalExamDetail(
            **card.model_dump(),
            university=_brief(r.university),
            unit=UnitBrief(
                id=r.unit.id,
                kind=r.unit.kind,
                name=r.unit.name,
                departments=departments.get(r.unit.id, []),
            ),
            prompt_text=r.exam.prompt_text,
            conditions=r.exam.conditions,
            allowed_materials=r.exam.allowed_materials,
            paper_size=r.exam.paper_size,
            materials=[
                MaterialImage(id=m.id, image_url=m.image_url, caption=m.caption) for m in materials
            ],
            source_note=r.exam.source_note
            if r.exam.data_status == CatalogDataStatus.VERIFIED
            else None,
            department=await self._selected(r.exam, department_id),
        )

    async def _selected(
        self, exam: PracticalExam, department_id: uuid.UUID | None
    ) -> SelectedDepartment | None:
        if department_id is None:
            return None
        dept, link = await self._department_link(exam, department_id)
        return SelectedDepartment(
            id=dept.id,
            name=dept.name,
            demo_mapping=link.mapping_status == DepartmentMappingStatus.DEMO,
        )

    async def get_exam(
        self, exam_id: uuid.UUID, department_id: uuid.UUID | None = None
    ) -> PracticalExamDetail:
        return await self._exam_detail(await self._exam_row(exam_id), department_id)

    # ------------------------------------------------------------------ 선택 순서 (v1.5)

    async def get_selection(self, university_id: uuid.UUID) -> UniversitySelection:
        """대학 → 학년도 → 학과 → 수시·정시 → 실기 문제. 학과는 각각 독립 선택지이고, 여러 학과가
        같은 실기고사를 공유하면 같은 실기고사 ID로 연결한다 (학년도별 매핑)."""
        u = await self._university(university_id)
        units = (await self._units([u.id])).get(u.id, [])
        unit_ids = [x.id for x in units]
        counts = await self._exam_counts(unit_ids)
        trends = await self._published_trends([u.id])
        card = self._card(u, units, counts, trends)
        exams: list[PracticalExam] = []
        links: list[ExamUnitDepartment] = []
        if unit_ids:
            exams = list(
                (
                    await self.session.execute(
                        select(PracticalExam)
                        .where(
                            PracticalExam.unit_id.in_(unit_ids),
                            PracticalExam.is_active,
                            self._visible(PracticalExam.data_status),
                        )
                        .order_by(PracticalExam.sort_order, PracticalExam.title)
                    )
                ).scalars()
            )
            links = list(
                (
                    await self.session.execute(
                        select(ExamUnitDepartment).where(ExamUnitDepartment.unit_id.in_(unit_ids))
                    )
                ).scalars()
            )
        accepted = await self._has_accepted([e.id for e in exams])
        cards = {e.id: self._exam_card(e, e.id in accepted) for e in exams}
        departments = list(
            (
                await self.session.execute(
                    select(Department)
                    .where(
                        Department.university_id == u.id,
                        Department.is_active,
                        self._visible(Department.data_status),
                    )
                    .order_by(Department.sort_order, Department.name)
                )
            ).scalars()
        )
        unified = card.selection == "UNIFIED"
        offerings: dict[tuple[uuid.UUID | None, int, AdmissionTrack], Offering] = {}
        for e in exams:
            if unified:
                targets: list[tuple[uuid.UUID | None, bool]] = [(None, False)]
            else:
                targets = [
                    (link.department_id, link.mapping_status == DepartmentMappingStatus.DEMO)
                    for link in links
                    if link.unit_id == e.unit_id and _covers(link, e.admission_year)
                ]
            for dept_id, demo in targets:
                key = (dept_id, e.admission_year, e.track)
                off = offerings.get(key)
                if off is None:
                    off = offerings[key] = Offering(
                        department_id=dept_id,
                        admission_year=e.admission_year,
                        track=e.track,
                        track_label=ADMISSION_TRACK_LABELS[e.track],
                        demo_mapping=demo,
                        exams=[],
                    )
                off.exams.append(cards[e.id])
        dept_years: dict[uuid.UUID, set[int]] = defaultdict(set)
        dept_unit: dict[uuid.UUID, uuid.UUID] = {}
        for o in offerings.values():
            if o.department_id is not None:
                dept_years[o.department_id].add(o.admission_year)
                dept_unit.setdefault(o.department_id, o.exams[0].unit_id)

        def dept_trend(d: Department) -> TrendText | None:
            own = trends.get((u.id, None, d.id))
            if own is None and d.id in dept_unit:
                own = trends.get((u.id, dept_unit[d.id], None))
            return _trend(own)

        choices = [
            DepartmentChoice(
                id=d.id,
                name=d.name,
                trend=dept_trend(d),
                years=sorted(dept_years.get(d.id, set()), reverse=True),
            )
            for d in departments
        ]
        return UniversitySelection(
            university=card,
            years=sorted({e.admission_year for e in exams}, reverse=True),
            tracks=[AdmissionTrack.EARLY, AdmissionTrack.REGULAR],
            departments=[] if unified else choices,
            offerings=sorted(offerings.values(), key=lambda o: (-o.admission_year, o.track.value)),
        )

    # ------------------------------------------------------------------ 응시

    def _artworks(self) -> ArtworkService:
        return ArtworkService(self.session, self.settings, self.storage)

    async def _attempt(
        self, owner: Profile, attempt_id: uuid.UUID, *, for_update: bool = False
    ) -> MockExamAttempt:
        stmt = (
            select(MockExamAttempt)
            .join(Artwork, Artwork.id == MockExamAttempt.artwork_id)
            .where(
                MockExamAttempt.id == attempt_id,
                MockExamAttempt.owner_id == owner.id,
                MockExamAttempt.status != MockExamAttemptStatus.ABANDONED,
                Artwork.deleted_at.is_(None),
            )
        )
        if for_update:
            stmt = stmt.with_for_update(of=MockExamAttempt)
        attempt = (await self.session.execute(stmt)).scalar_one_or_none()
        if attempt is None:
            raise NotFoundError("Mock exam attempt not found")
        return attempt

    async def _attempt_row(self, attempt: MockExamAttempt) -> _ExamRow:
        """응시 당시 실기고사 (이후 숨김·DEMO 숨김이어도 내 기록은 계속 보인다)."""
        row = (
            await self.session.execute(
                select(PracticalExam, ExamUnit, University)
                .join(ExamUnit, ExamUnit.id == PracticalExam.unit_id)
                .join(University, University.id == ExamUnit.university_id)
                .where(PracticalExam.id == attempt.exam_id)
            )
        ).one()
        return _ExamRow(*row)

    @staticmethod
    def _summary(a: MockExamAttempt, r: _ExamRow) -> AttemptSummary:
        return AttemptSummary(
            id=a.id,
            status=a.status,
            artwork_id=a.artwork_id,
            university=_brief(r.university),
            unit_name=r.unit.name,
            department_name=a.department_name,
            exam_id=r.exam.id,
            exam_title=r.exam.title,
            admission_year=r.exam.admission_year,
            track=r.exam.track,
            track_label=ADMISSION_TRACK_LABELS[r.exam.track],
            exam_data_status=r.exam.data_status,
            started_at=a.started_at,
            submitted_at=a.submitted_at,
            elapsed_seconds=a.elapsed_seconds,
            time_limit_minutes=a.time_limit_minutes,
            over_time_limit=a.over_time_limit,
            final_photo_id=a.final_photo_id,
        )

    async def _detail(self, owner: Profile, attempt: MockExamAttempt) -> AttemptDetail:
        r = await self._attempt_row(attempt)
        artwork = await self._artworks().owned(owner, attempt.artwork_id)
        timer = await ArtworkTimerService(self.session, self.settings).read(artwork)
        comparison, fb = await self._comparison(owner, attempt, r)
        feedback = None
        if fb is not None:
            feedback = FeedbackText(
                common_traits=fb.common_traits,
                similarities=fb.similarities,
                differences=fb.differences,
                suggestions=fb.suggestions,
                basis=self._basis(r),
                sections=await self._feedback_sections(fb, r.exam.id),
            )
        return AttemptDetail(
            **self._summary(attempt, r).model_dump(),
            exam=await self._exam_detail(r),
            timer=timer,
            comparison=comparison,
            feedback=feedback,
        )

    async def _feedback_sections(
        self, fb: MockExamFeedback, exam_id: uuid.UUID
    ) -> FeedbackSections | None:
        """v1.7 단계별 키워드·항목: 저장된 분석 결과만 읽는다 (AI 호출 없음, 기존 결과도 그대로)."""
        if fb.analysis_id is None:
            return None
        analysis = await self.session.get(MockExamInternalAnalysis, fb.analysis_id)
        if analysis is None:
            return None
        rows = (
            await self.session.execute(
                select(ExamCommonFeature.feature_key, ExamCommonFeature.evidence).where(
                    ExamCommonFeature.exam_id == exam_id,
                    ExamCommonFeature.analysis_version == analysis.analysis_version,
                )
            )
        ).all()
        common = [
            (key, str(ev.get("label") or key), float(ev.get("ratio") or 0))
            for key, ev in rows
            if isinstance(ev, dict) and ev.get("common")
        ]
        return build_sections(analysis.comparison, list(fb.improvement_keys or []), common)

    @staticmethod
    def _basis(r: _ExamRow) -> str:
        track = ADMISSION_TRACK_LABELS[r.exam.track]
        base = f"같은 실기고사({r.exam.admission_year}학년도 {track})의 합격작과 비교했어요."
        if r.exam.source_campus:
            base += f" 합격작 출처: {r.university.name} {r.exam.source_campus} (기능 시연용 연결)."
        return base

    async def _current_feedback(self, attempt: MockExamAttempt) -> MockExamFeedback | None:
        """현재 최종 완성작에 대한 공개 피드백 (사진이 바뀌었으면 None)."""
        if attempt.final_photo_id is None:
            return None
        return (
            await self.session.execute(
                select(MockExamFeedback)
                .where(
                    MockExamFeedback.attempt_id == attempt.id,
                    MockExamFeedback.status == PublicationStatus.PUBLISHED,
                    MockExamFeedback.photo_id == attempt.final_photo_id,
                )
                .order_by(MockExamFeedback.published_at.desc().nullslast())
                .limit(1)
            )
        ).scalar_one_or_none()

    async def _consent_state(self, user_id: uuid.UUID) -> consent_policy.ConsentState:
        purpose = AiConsentPurpose.MOCK_EXAM_COMPARISON
        consent = (
            await self.session.execute(
                select(AiProcessingConsent).where(
                    AiProcessingConsent.user_id == user_id,
                    AiProcessingConsent.provider
                    == consent_policy.provider_for(self.settings, purpose),
                    AiProcessingConsent.purpose == purpose,
                    AiProcessingConsent.revoked_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        return consent_policy.evaluate(consent, self.settings, purpose)

    def _dedupe_key(self, attempt: MockExamAttempt) -> str:
        return f"mock:{attempt.id}:{attempt.final_photo_id}:{analysis_version(self.settings)}"[:100]

    async def _latest_job(self, attempt: MockExamAttempt) -> AiProcessingJob | None:
        return (
            await self.session.execute(
                select(AiProcessingJob)
                .where(
                    AiProcessingJob.job_type == AiJobType.MOCK_EXAM_ANALYZE,
                    AiProcessingJob.dedupe_key == self._dedupe_key(attempt),
                )
                .order_by(AiProcessingJob.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    async def _comparison(
        self, owner: Profile, attempt: MockExamAttempt, r: _ExamRow
    ) -> tuple[ComparisonState, MockExamFeedback | None]:
        """비교 분석 상태 + (있으면) 현재 사진의 공개 피드백."""
        if not self.settings.mock_exam_analysis_active:
            return ComparisonState(enabled=False, status="PREPARING"), None
        if not await reference_ready(
            self.session, attempt.exam_id, analysis_version(self.settings)
        ):
            return ComparisonState(enabled=False, status="UNAVAILABLE"), None
        if attempt.status != MockExamAttemptStatus.SUBMITTED:
            return ComparisonState(enabled=True, status="NOT_SUBMITTED"), None
        if not await self._final_photo_active(attempt):
            # 제출한 완성작 사진을 지우거나 교체함 → 예전 피드백을 새 사진 결과처럼 보여 주지 않는다
            return (
                ComparisonState(enabled=True, status="STALE", reason="FINAL_PHOTO_CHANGED"),
                None,
            )
        fb = await self._current_feedback(attempt)
        if fb is not None:
            return ComparisonState(enabled=True, status="READY"), fb
        job = await self._latest_job(attempt)
        if job is not None and job.status == AiJobStatus.QUEUED:
            return ComparisonState(enabled=True, status="QUEUED"), None
        if job is not None and job.status == AiJobStatus.RUNNING:
            return ComparisonState(enabled=True, status="RUNNING"), None
        consent = await self._consent_state(owner.id)
        if not consent.is_valid:
            return (
                ComparisonState(enabled=True, status="CONSENT_REQUIRED", reason=consent.reason),
                None,
            )
        if job is not None and job.status in (AiJobStatus.FAILED, AiJobStatus.CANCELLED):
            return (
                ComparisonState(
                    enabled=True, status="FAILED", reason=job.last_error_code, can_request=True
                ),
                None,
            )
        earlier = await self.session.scalar(
            select(func.count())
            .select_from(MockExamFeedback)
            .where(MockExamFeedback.attempt_id == attempt.id)
        )
        status = "STALE" if earlier else "NOT_REQUESTED"
        return ComparisonState(enabled=True, status=status, can_request=True), None

    async def request_analysis(
        self, owner: Profile, attempt_id: uuid.UUID, token: str
    ) -> ComparisonState:
        """합격작 비교 분석 요청.

        같은 사진·버전으로 진행 중이거나 결과가 있으면 새로 만들지 않는다."""
        attempt = await self._attempt(owner, attempt_id)
        r = await self._attempt_row(attempt)
        state, _ = await self._comparison(owner, attempt, r)
        if state.status in ("PREPARING", "UNAVAILABLE"):
            raise ConflictError(
                "Accepted-work comparison is not available for this exam",
                code=ErrorCode.MOCK_EXAM_ANALYSIS_UNAVAILABLE,
            )
        if state.status == "NOT_SUBMITTED":
            raise ConflictError(
                "Submit the final work first", code=ErrorCode.MOCK_EXAM_NOT_SUBMITTED
            )
        if state.status == "CONSENT_REQUIRED":
            raise ConflictError("AI consent required", code=ErrorCode.AI_CONSENT_REQUIRED)
        if not state.can_request:
            return state  # READY·QUEUED·RUNNING → 그대로 (중복 호출 없음)
        await self._check_limits(owner)
        photo = await self._final_photo_any(attempt)
        if self.storage is None:
            raise StorageNotConfiguredError()
        try:
            urls = await self.storage.create_signed_urls(
                [photo.storage_path],
                access_token=token,
                expires_in=self.settings.image_edit_source_url_seconds,
            )
        except StorageError:
            raise StorageUnavailableError() from None
        if photo.storage_path not in urls:
            raise StorageUnavailableError()
        now = clock.utc_now()
        self.session.add(
            AiProcessingJob(
                id=uuid.uuid4(),
                job_type=AiJobType.MOCK_EXAM_ANALYZE,
                status=AiJobStatus.QUEUED,
                artwork_id=attempt.artwork_id,
                owner_id=owner.id,
                requested_by=owner.id,
                dedupe_key=self._dedupe_key(attempt),
                attempts=0,
                max_attempts=2,
                run_after=now,
                source_url=urls[photo.storage_path],
                source_url_expires_at=now
                + timedelta(seconds=self.settings.image_edit_source_url_seconds),
                params={
                    "attempt_id": str(attempt.id),
                    "photo_id": str(photo.id),
                    "photo_sha256": photo.sha256,
                },
            )
        )
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()  # 동시에 두 번 누름 → 먼저 만든 작업을 쓴다
        attempt = await self._attempt(owner, attempt_id)
        state, _ = await self._comparison(owner, attempt, r)
        return state

    async def _check_limits(self, owner: Profile) -> None:
        """학생별 하루·한 달 요청 수, 서비스 전체 이번 달 비용 상한 (외부 AI 호출 전에 막음)."""
        settings = self.settings
        day_start, _ = clock.local_day_bounds(clock.local_today())
        month_start = clock.local_month_start()

        async def requested(since: object) -> int:
            return int(
                await self.session.scalar(
                    select(func.count())
                    .select_from(AiProcessingJob)
                    .where(
                        AiProcessingJob.owner_id == owner.id,
                        AiProcessingJob.job_type == AiJobType.MOCK_EXAM_ANALYZE,
                        AiProcessingJob.created_at >= since,
                    )
                )
                or 0
            )

        if await requested(day_start) >= settings.mock_exam_user_daily_limit:
            raise RateLimitedError(
                "Daily comparison limit reached", code=ErrorCode.MOCK_EXAM_LIMIT_REACHED
            )
        if await requested(month_start) >= settings.mock_exam_user_monthly_limit:
            raise RateLimitedError(
                "Monthly comparison limit reached", code=ErrorCode.MOCK_EXAM_LIMIT_REACHED
            )
        if await monthly_spent(self.session, settings) >= Decimal(
            str(settings.mock_exam_budget_usd)
        ):
            raise ConflictError(
                "Service AI budget for this month is used up",
                code=ErrorCode.MOCK_EXAM_BUDGET_REACHED,
            )

    async def _final_photo_active(self, attempt: MockExamAttempt) -> bool:
        found = await self.session.scalar(
            select(func.count())
            .select_from(ArtworkPhoto)
            .where(
                ArtworkPhoto.id == attempt.final_photo_id,
                ArtworkPhoto.artwork_id == attempt.artwork_id,
                ArtworkPhoto.status == PhotoStatus.ACTIVE,
            )
        )
        return bool(found)

    async def _final_photo_any(self, attempt: MockExamAttempt) -> ArtworkPhoto:
        photo = (
            await self.session.execute(
                select(ArtworkPhoto).where(
                    ArtworkPhoto.id == attempt.final_photo_id,
                    ArtworkPhoto.artwork_id == attempt.artwork_id,
                    ArtworkPhoto.status == PhotoStatus.ACTIVE,
                )
            )
        ).scalar_one_or_none()
        if photo is None or not photo.sha256:
            raise ConflictError(
                "The submitted final photo is no longer available",
                code=ErrorCode.MOCK_EXAM_FINAL_PHOTO_INVALID,
            )
        return photo

    async def for_artwork(self, owner: Profile, artwork_id: uuid.UUID) -> ArtworkMockExam:
        """아카이브 작품 → 연결된 응시 (모의고사 작품이 아니면 404)."""
        attempt = (
            await self.session.execute(
                select(MockExamAttempt)
                .join(Artwork, Artwork.id == MockExamAttempt.artwork_id)
                .where(
                    MockExamAttempt.artwork_id == artwork_id,
                    MockExamAttempt.owner_id == owner.id,
                    MockExamAttempt.status != MockExamAttemptStatus.ABANDONED,
                    Artwork.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if attempt is None:
            raise NotFoundError("Mock exam attempt not found")
        r = await self._attempt_row(attempt)
        comparison, _ = await self._comparison(owner, attempt, r)
        return ArtworkMockExam(attempt=self._summary(attempt, r), comparison=comparison)

    async def _abandon_orphans(self, owner: Profile, exam_id: uuid.UUID) -> None:
        """작품을 아카이브에서 지운 진행 중 응시는 포기 처리 (새로 시작할 수 있게)."""
        stale = (
            await self.session.execute(
                select(MockExamAttempt)
                .join(Artwork, Artwork.id == MockExamAttempt.artwork_id)
                .where(
                    MockExamAttempt.owner_id == owner.id,
                    MockExamAttempt.exam_id == exam_id,
                    MockExamAttempt.status == MockExamAttemptStatus.IN_PROGRESS,
                    Artwork.deleted_at.isnot(None),
                )
                .with_for_update(of=MockExamAttempt)
            )
        ).scalars()
        now = clock.utc_now()
        for a in stale:
            a.status = MockExamAttemptStatus.ABANDONED
            a.ended_at = now
        await self.session.flush()

    async def _in_progress(self, owner: Profile, exam_id: uuid.UUID) -> MockExamAttempt | None:
        return (
            await self.session.execute(
                select(MockExamAttempt)
                .join(Artwork, Artwork.id == MockExamAttempt.artwork_id)
                .where(
                    MockExamAttempt.owner_id == owner.id,
                    MockExamAttempt.exam_id == exam_id,
                    MockExamAttempt.status == MockExamAttemptStatus.IN_PROGRESS,
                    Artwork.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()

    async def start(
        self, owner: Profile, exam_id: uuid.UUID, department_id: uuid.UUID | None = None
    ) -> tuple[AttemptDetail, bool]:
        """응시 시작. 같은 실기고사의 진행 중 응시가 있으면 그것을 돌려준다 (created=False).

        v1.5: 학과를 고르면 그 학년도에 이 실기고사와 연결된 학과인지 확인하고 이름을 기록한다
        (여러 학과가 같은 실기고사를 공유해도 학생 화면에는 고른 학과가 보인다)."""
        r = await self._exam_row(exam_id)
        department = (
            (await self._department_link(r.exam, department_id))[0] if department_id else None
        )
        existing = await self._in_progress(owner, exam_id)
        if existing is not None:
            return await self._detail(owner, existing), False
        await self._abandon_orphans(owner, exam_id)

        e = r.exam
        title = " ".join(
            [r.university.name]
            + ([department.name] if department else [])
            + [f"{e.admission_year}학년도", ADMISSION_TRACK_LABELS[e.track]]
        )
        title = f"{title} 실기 모의고사 · {e.title}"[:200]
        data = ArtworkCreate(
            title=title,
            practical_type=e.practical_type,
            work_category=ArtworkWorkCategory.MOCK_EXAM,
            topic=(e.topic or None) and e.topic[:200],
            exam_materials=(e.materials_text or None) and e.materials_text[:500],
            time_limit_minutes=e.time_limit_minutes,
            paper_size=(e.paper_size or None) and e.paper_size[:50],
            exam_conditions=(e.conditions or None) and e.conditions[:500],
            stages=[StageSpecIn(name=name) for name in ATTEMPT_STAGES],
        )
        try:
            created = await self._artworks().create(owner, data, commit=False)
            now = clock.utc_now()
            attempt = MockExamAttempt(
                id=uuid.uuid4(),
                owner_id=owner.id,
                exam_id=e.id,
                artwork_id=created.id,
                status=MockExamAttemptStatus.IN_PROGRESS,
                started_at=now,
                time_limit_minutes=e.time_limit_minutes,
                over_time_limit=False,
                department_id=department.id if department else None,
                department_name=department.name if department else None,
            )
            self.session.add(attempt)
            await self.session.flush()
            # 타이머 START (커밋 포함) → 작품·응시·시작 이벤트가 한 트랜잭션
            await ArtworkTimerService(self.session, self.settings).record(
                owner, created.id, TimerEventCreate(event=TimerEventType.START)
            )
        except IntegrityError:
            # 동시에 두 번 시작 (진행 중 응시 유니크) → 먼저 만든 응시로 이어서
            await self.session.rollback()
            existing = await self._in_progress(owner, exam_id)
            if existing is None:
                raise
            return await self._detail(owner, existing), False
        return await self._detail(owner, attempt), True

    async def list_mine(
        self, owner: Profile, status: MockExamAttemptStatus | None
    ) -> list[AttemptSummary]:
        stmt = (
            select(MockExamAttempt, PracticalExam, ExamUnit, University)
            .join(Artwork, Artwork.id == MockExamAttempt.artwork_id)
            .join(PracticalExam, PracticalExam.id == MockExamAttempt.exam_id)
            .join(ExamUnit, ExamUnit.id == PracticalExam.unit_id)
            .join(University, University.id == ExamUnit.university_id)
            .where(
                MockExamAttempt.owner_id == owner.id,
                MockExamAttempt.status != MockExamAttemptStatus.ABANDONED,
                Artwork.deleted_at.is_(None),
            )
            .order_by(MockExamAttempt.started_at.desc())
            .limit(100)
        )
        if status is not None:
            stmt = stmt.where(MockExamAttempt.status == status)
        rows = (await self.session.execute(stmt)).all()
        return [self._summary(a, _ExamRow(e, u, uni)) for a, e, u, uni in rows]

    async def get(self, owner: Profile, attempt_id: uuid.UUID) -> AttemptDetail:
        return await self._detail(owner, await self._attempt(owner, attempt_id))

    async def _final_photo(self, artwork_id: uuid.UUID, photo_id: uuid.UUID) -> ArtworkPhoto:
        """완성(마지막) 단계의 업로드 완료 사진만 최종 완성작이 될 수 있다."""
        photo = (
            await self.session.execute(
                select(ArtworkPhoto)
                .join(ArtworkStageDef, ArtworkStageDef.id == ArtworkPhoto.stage_id)
                .where(
                    ArtworkPhoto.id == photo_id,
                    ArtworkPhoto.artwork_id == artwork_id,
                    ArtworkPhoto.status == PhotoStatus.ACTIVE,
                    ArtworkPhoto.stage == ArtworkStage.FINAL,
                    ArtworkStageDef.archived_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if photo is None:
            raise ConflictError(
                "The final artwork must be an uploaded photo of the last (완성) stage",
                code=ErrorCode.MOCK_EXAM_FINAL_PHOTO_INVALID,
            )
        return photo

    async def submit(
        self, owner: Profile, attempt_id: uuid.UUID, final_photo_id: uuid.UUID, token: str
    ) -> AttemptDetail:
        """완성작 제출. 다시 보내도 안전하다 (타이머 정지·작품 완료는 멱등, 같은 사진이면 200).

        제한 시간을 넘겨도 막지 않고 over_time_limit만 기록한다. 분석 요청은 만들지 않는다 (1단계).
        """
        attempt = await self._attempt(owner, attempt_id)
        if attempt.status == MockExamAttemptStatus.SUBMITTED:
            if attempt.final_photo_id == final_photo_id:
                return await self._detail(owner, attempt)
            raise ConflictError(
                "This mock exam is already submitted", code=ErrorCode.MOCK_EXAM_NOT_IN_PROGRESS
            )
        await self._final_photo(attempt.artwork_id, final_photo_id)

        timers = ArtworkTimerService(self.session, self.settings)
        artwork = await self._artworks().owned(owner, attempt.artwork_id)
        timer = await timers.read(artwork)
        if timer.state in (TimerState.RUNNING, TimerState.PAUSED):
            timer = await timers.record(
                owner, attempt.artwork_id, TimerEventCreate(event=TimerEventType.STOP)
            )
        # 완료하면 사진 변경이 잠긴다 (제출한 완성작이 바뀌지 않게). 강사 첨삭은 계속 가능
        await self._artworks().complete(owner, attempt.artwork_id, token)

        attempt = await self._attempt(owner, attempt_id, for_update=True)
        if attempt.status != MockExamAttemptStatus.SUBMITTED:
            await self._final_photo(attempt.artwork_id, final_photo_id)
            now = clock.utc_now()
            attempt.status = MockExamAttemptStatus.SUBMITTED
            attempt.submitted_at = now
            attempt.ended_at = now
            attempt.final_photo_id = final_photo_id
            attempt.elapsed_seconds = timer.elapsed_seconds
            limit = attempt.time_limit_minutes
            attempt.over_time_limit = bool(limit and timer.elapsed_seconds > limit * 60)
            await self.session.commit()
        return await self._detail(owner, attempt)

    async def abandon(self, owner: Profile, attempt_id: uuid.UUID, token: str) -> None:
        """진행 중 응시 취소: 응시를 포기로 기록하고 작품(사진 포함)을 삭제한다."""
        attempt = await self._attempt(owner, attempt_id, for_update=True)
        if attempt.status != MockExamAttemptStatus.IN_PROGRESS:
            raise ConflictError(
                "Only an in-progress mock exam can be cancelled",
                code=ErrorCode.MOCK_EXAM_NOT_IN_PROGRESS,
            )
        attempt.status = MockExamAttemptStatus.ABANDONED
        attempt.ended_at = clock.utc_now()
        await self.session.commit()
        await self._artworks().delete(owner, attempt.artwork_id, token)

    # ------------------------------------------------------------------ 관리자 (내부)

    async def admin_exam_internal(self, exam_id: uuid.UUID) -> AdminExamInternal:
        exam = await self.session.get(PracticalExam, exam_id)
        if exam is None:
            raise NotFoundError("Practical exam not found")
        counts = dict(
            (
                await self.session.execute(
                    select(AcceptedWork.status, func.count())
                    .where(AcceptedWork.exam_id == exam_id)
                    .group_by(AcceptedWork.status)
                )
            ).all()
        )
        features = (
            await self.session.execute(
                select(ExamCommonFeature)
                .where(ExamCommonFeature.exam_id == exam_id)
                .order_by(ExamCommonFeature.frequency.desc(), ExamCommonFeature.feature_key)
            )
        ).scalars()
        return AdminExamInternal(
            exam_id=exam.id,
            data_status=exam.data_status,
            accepted_work_count=counts.get(AcceptedWorkStatus.ACTIVE, 0),
            excluded_work_count=counts.get(AcceptedWorkStatus.EXCLUDED, 0),
            common_features=[
                AdminCommonFeature(
                    feature_key=f.feature_key,
                    category=f.category.value,
                    description=f.description,
                    observed_work_ids=list(f.observed_work_ids or []),
                    frequency=f.frequency,
                    sample_size=f.sample_size,
                    metric_distribution=f.metric_distribution,
                    confidence=float(f.confidence) if f.confidence is not None else None,
                    model=f.model,
                    analysis_version=f.analysis_version,
                    computed_at=f.computed_at,
                )
                for f in features
            ],
            analysis_enabled=self.settings.mock_exam_analysis_enabled,
            works=[
                AdminAcceptedWork(
                    id=w.id,
                    original_filename=w.original_filename,
                    status=w.status.value,
                    exclusion_reason=w.exclusion_reason,
                    rights_status=w.rights_status.value,
                    analysis_status=w.analysis_status.value,
                    analysis_version=w.analysis_version,
                    analysis_error=w.analysis_error,
                    source=w.source,
                    source_campus=w.source_campus,
                    quality=w.quality,
                )
                for w in (
                    await self.session.execute(
                        select(AcceptedWork)
                        .where(AcceptedWork.exam_id == exam_id)
                        .order_by(AcceptedWork.original_filename)
                    )
                ).scalars()
            ],
        )

    async def admin_analysis_overview(self) -> AdminAnalysisOverview:
        version = analysis_version(self.settings)
        rows = (
            await self.session.execute(
                select(PracticalExam, ExamUnit, University)
                .join(ExamUnit, ExamUnit.id == PracticalExam.unit_id)
                .join(University, University.id == ExamUnit.university_id)
                .where(PracticalExam.id.in_(select(AcceptedWork.exam_id).distinct()))
                .order_by(University.name, PracticalExam.admission_year)
            )
        ).all()
        exams = []
        for e, unit, uni in rows:
            counts = dict(
                (
                    await self.session.execute(
                        select(AcceptedWork.analysis_status, func.count())
                        .where(
                            AcceptedWork.exam_id == e.id,
                            AcceptedWork.status == AcceptedWorkStatus.ACTIVE,
                        )
                        .group_by(AcceptedWork.analysis_status)
                    )
                ).all()
            )
            by_status = dict(
                (
                    await self.session.execute(
                        select(AcceptedWork.status, func.count())
                        .where(AcceptedWork.exam_id == e.id)
                        .group_by(AcceptedWork.status)
                    )
                ).all()
            )
            exams.append(
                AdminExamAnalysis(
                    exam_id=e.id,
                    university=uni.name,
                    unit_name=unit.name,
                    admission_year=e.admission_year,
                    track=e.track,
                    works_by_status={k.value: v for k, v in by_status.items()},
                    analyzed=counts.get(AnalysisRunStatus.SUCCEEDED, 0),
                    failed=counts.get(AnalysisRunStatus.FAILED, 0),
                    reference_ready=await reference_ready(self.session, e.id, version),
                )
            )
        student = dict(
            (
                await self.session.execute(
                    select(MockExamInternalAnalysis.status, func.count()).group_by(
                        MockExamInternalAnalysis.status
                    )
                )
            ).all()
        )
        usage_rows = (
            await self.session.execute(
                select(
                    MockExamAiCall.purpose,
                    MockExamAiCall.model,
                    func.count(),
                    func.count().filter(MockExamAiCall.status != "OK"),
                    func.coalesce(func.sum(MockExamAiCall.input_tokens), 0),
                    func.coalesce(func.sum(MockExamAiCall.output_tokens), 0),
                    func.coalesce(func.sum(MockExamAiCall.estimated_cost_usd), 0),
                    func.coalesce(func.avg(MockExamAiCall.latency_ms), 0),
                )
                .group_by(MockExamAiCall.purpose, MockExamAiCall.model)
                .order_by(MockExamAiCall.purpose, MockExamAiCall.model)
            )
        ).all()
        usage = [
            AdminAiUsage(
                purpose=p.value,
                model=m,
                calls=n,
                errors=err,
                input_tokens=int(i),
                output_tokens=int(o),
                estimated_cost_usd=float(c),
                avg_latency_ms=int(lat),
            )
            for p, m, n, err, i, o, c, lat in usage_rows
        ]
        return AdminAnalysisOverview(
            analysis_version=version,
            analysis_active=self.settings.mock_exam_analysis_active,
            budget_usd=self.settings.mock_exam_budget_usd,
            spent_estimated_usd=round(sum(u.estimated_cost_usd for u in usage), 6),
            exams=exams,
            student_analyses={k.value: v for k, v in student.items()},
            usage=usage,
        )

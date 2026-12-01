"""실기 모의고사 (v1.4, 1단계: 대학 선택 → 응시 → 완성작 제출).

세 묶음으로 나눈다. 모두 RLS 활성화(정책 없음) → PostgREST 직접 접근 차단, 백엔드만 접근.

1. 입시 카탈로그 (학생 조회 가능, 관리자·스크립트만 수정)
   universities → exam_units(실기 모집단위·그룹) ↔ departments (exam_unit_departments, 학년도 범위)
   → practical_exams(실기고사 고유 ID: 학년도 × 수시·정시 × 실기 문제) → practical_exam_materials
   모든 행에 `data_status`(VERIFIED / UNVERIFIED / DEMO)와 출처를 둔다. DEMO는 화면 시연용 임시
   데이터로 실제 입시 정보와 섞이지 않게 화면에 항상 표시한다.

2. 내부 분석 데이터 (학생 API에서 절대 읽지 않음, 관리자 전용)
   accepted_works(합격작) → accepted_work_metrics(OpenCV 정량 지표) / accepted_work_features
   (Gemini 미술적 특징) → exam_common_features(실기고사별 공통 특징·빈도·분포)
   → trend_analyses(대학·단위별 연도 경향 통계)
   art_feature_taxonomy: 표준 특징 키 + 동의어 (같은 의미가 다른 특징으로 중복 집계되지 않게)

3. 학생 응시 기록
   mock_exam_attempts: 학생 1명 × 실기고사 1개 응시 = 작품(artworks, work_category=MOCK_EXAM) 1개.
   단계 사진·타이머·첨삭은 기존 작품 기능을 그대로 쓴다.
   mock_exam_internal_analyses (내부) / mock_exam_feedbacks (학생 공개용 글만)

학생에게 보여 주는 글(trend_summaries, mock_exam_feedbacks)은 내부 통계 표와 분리한다. 수치·점수·
유사도는 공개 표에 저장하지 않는다.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    false,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_column
from app.models.enums import (
    AcceptedWorkStatus,
    AdmissionTrack,
    AnalysisRunStatus,
    ArtFeatureCategory,
    CatalogDataStatus,
    MockExamAttemptStatus,
    MockExamUnitKind,
    PracticalType,
    PublicationStatus,
)

MIN_ADMISSION_YEAR = 2000
MAX_ADMISSION_YEAR = 2100
_YEAR_RANGE = f"BETWEEN {MIN_ADMISSION_YEAR} AND {MAX_ADMISSION_YEAR}"


def _data_status() -> Mapped[CatalogDataStatus]:
    return mapped_column(
        enum_column(CatalogDataStatus, "data_status"),
        default=CatalogDataStatus.UNVERIFIED,
        server_default=CatalogDataStatus.UNVERIFIED.value,
    )


# ============================================================================ 1. 입시 카탈로그


class University(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """대학 (캠퍼스가 다르면 다른 행). 목록은 프론트에 하드코딩하지 않고 이 표에서 읽는다."""

    __tablename__ = "universities"
    __table_args__ = (
        UniqueConstraint("slug"),
        CheckConstraint("length(btrim(name)) > 0", name="name_not_blank"),
        Index("ix_universities_active_sort", "is_active", "sort_order", "name"),
    )

    # 관리·가져오기용 고정 키 (예: konkuk-seoul). 화면에는 쓰지 않는다
    slug: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(100))
    campus: Mapped[str | None] = mapped_column(String(50))
    # 공식 로고 파일 주소. 공식 UI 자료의 이용 조건을 확인한 것만 넣는다 (없으면 기본 아이콘)
    logo_url: Mapped[str | None] = mapped_column(String(500))
    logo_source: Mapped[str | None] = mapped_column(String(300))  # 로고 출처·이용 조건 메모
    data_status: Mapped[CatalogDataStatus] = _data_status()
    source_note: Mapped[str | None] = mapped_column(String(500))  # 확인한 모집요강 등
    verified_at: Mapped[datetime | None]
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=true(), default=True)
    sort_order: Mapped[int] = mapped_column(Integer, server_default=text("100"), default=100)


class Department(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """학과 (모집 학과 이름). 실기고사와는 exam_unit_departments로만 연결한다."""

    __tablename__ = "departments"
    __table_args__ = (
        UniqueConstraint("university_id", "name"),
        CheckConstraint("length(btrim(name)) > 0", name="name_not_blank"),
    )

    university_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("universities.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(100))
    data_status: Mapped[CatalogDataStatus] = _data_status()
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=true(), default=True)


class ExamUnit(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """실기 모집단위·그룹: 같은 실기고사를 보는 학과 묶음 (학과별·그룹·학부·통합).

    대학 안의 활성 단위가 UNIFIED 하나뿐이면 학과 선택 단계를 생략한다.
    """

    __tablename__ = "exam_units"
    __table_args__ = (
        UniqueConstraint("university_id", "name"),
        UniqueConstraint("id", "university_id"),
        CheckConstraint("length(btrim(name)) > 0", name="name_not_blank"),
        Index("ix_exam_units_university", "university_id", "is_active", "sort_order"),
    )

    university_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("universities.id", ondelete="CASCADE")
    )
    kind: Mapped[MockExamUnitKind] = mapped_column(enum_column(MockExamUnitKind, "kind"))
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(500))
    data_status: Mapped[CatalogDataStatus] = _data_status()
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=true(), default=True)
    sort_order: Mapped[int] = mapped_column(Integer, server_default=text("100"), default=100)


class ExamUnitDepartment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """실기 단위 ↔ 학과 매핑. 학년도에 따라 그룹 구성이 바뀔 수 있어 적용 학년도 범위를 둔다."""

    __tablename__ = "exam_unit_departments"
    __table_args__ = (
        UniqueConstraint("unit_id", "department_id", "first_year"),
        CheckConstraint(f"first_year IS NULL OR first_year {_YEAR_RANGE}", name="first_year_range"),
        CheckConstraint(
            "last_year IS NULL OR first_year IS NULL OR last_year >= first_year",
            name="year_order",
        ),
    )

    unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exam_units.id", ondelete="CASCADE"))
    department_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("departments.id", ondelete="CASCADE")
    )
    first_year: Mapped[int | None] = mapped_column(Integer)  # NULL = 처음부터
    last_year: Mapped[int | None] = mapped_column(Integer)  # NULL = 지금까지


class PracticalExam(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """실기고사 1개 = 모집단위 × 학년도 × 수시·정시 × 실기 문제. 비교·응시의 기준 고유 ID.

    공식 확인되지 않은 항목은 NULL로 둔다 (임의로 채우지 않음).
    """

    __tablename__ = "practical_exams"
    __table_args__ = (
        UniqueConstraint("unit_id", "admission_year", "track", "title"),
        CheckConstraint(f"admission_year {_YEAR_RANGE}", name="admission_year_range"),
        CheckConstraint("length(btrim(title)) > 0", name="title_not_blank"),
        CheckConstraint(
            "time_limit_minutes IS NULL OR time_limit_minutes BETWEEN 1 AND 1440",
            name="time_limit_range",
        ),
        Index("ix_practical_exams_unit_year", "unit_id", "admission_year", "track"),
    )

    unit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exam_units.id", ondelete="CASCADE"))
    admission_year: Mapped[int] = mapped_column(Integer)  # 학년도
    track: Mapped[AdmissionTrack] = mapped_column(enum_column(AdmissionTrack, "track"))
    practical_type: Mapped[PracticalType | None] = mapped_column(
        enum_column(PracticalType, "practical_type")
    )
    title: Mapped[str] = mapped_column(String(200))  # 실기 문제 구분 이름 (예: 1교시)
    prompt_text: Mapped[str | None] = mapped_column(Text)  # 실기 문제 원문
    topic: Mapped[str | None] = mapped_column(String(200))  # 출제 주제
    materials_text: Mapped[str | None] = mapped_column(String(500))  # 제시 소재
    conditions: Mapped[str | None] = mapped_column(String(1000))  # 출제 조건
    time_limit_minutes: Mapped[int | None] = mapped_column(Integer)
    allowed_materials: Mapped[str | None] = mapped_column(String(300))  # 사용 가능 재료
    paper_size: Mapped[str | None] = mapped_column(String(50))  # 용지 규격
    problem_image_url: Mapped[str | None] = mapped_column(String(500))  # 문제지 이미지
    data_status: Mapped[CatalogDataStatus] = _data_status()
    source_note: Mapped[str | None] = mapped_column(String(500))
    verified_at: Mapped[datetime | None]
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=true(), default=True)
    sort_order: Mapped[int] = mapped_column(Integer, server_default=text("100"), default=100)


class PracticalExamMaterial(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """제시 소재 이미지 (실기고사당 0~N장)."""

    __tablename__ = "practical_exam_materials"
    __table_args__ = (
        UniqueConstraint("exam_id", "position"),
        CheckConstraint("position >= 0", name="position_nonnegative"),
    )

    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("practical_exams.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    image_url: Mapped[str] = mapped_column(String(500))
    caption: Mapped[str | None] = mapped_column(String(200))
    source_note: Mapped[str | None] = mapped_column(String(300))


# ============================================================================ 2. 내부 분석 데이터


class ArtFeatureTaxonomy(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """표준 미술적 특징 키 + 동의어. Gemini가 낸 표현을 이 키로 묶어 빈도를 센다."""

    __tablename__ = "art_feature_taxonomy"
    __table_args__ = (UniqueConstraint("key"),)

    key: Mapped[str] = mapped_column(String(80))  # 예: color.high_saturation_variety
    category: Mapped[ArtFeatureCategory] = mapped_column(
        enum_column(ArtFeatureCategory, "category")
    )
    label: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(500))
    synonyms: Mapped[list[str]] = mapped_column(
        ARRAY(String(100)), server_default=text("'{}'::varchar[]"), default=list
    )
    # 이 키로 합쳐진 키 (동의어 정리 이력). NULL = 대표 키
    merged_into_key: Mapped[str | None] = mapped_column(String(80))


class AcceptedWork(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """합격작 이미지 1장. 반드시 실기고사 1개에 연결한다 (다른 실기고사와 섞지 않음)."""

    __tablename__ = "accepted_works"
    __table_args__ = (
        UniqueConstraint("exam_id", "sha256"),  # 같은 실기고사의 중복 이미지 방지
        Index("ix_accepted_works_exam", "exam_id", "status"),
    )

    exam_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("practical_exams.id", ondelete="RESTRICT")
    )
    original_path: Mapped[str] = mapped_column(String(512))  # 원본 (비공개 저장소)
    analysis_path: Mapped[str | None] = mapped_column(String(512))  # 분석용 전처리본 (분리 관리)
    sha256: Mapped[str] = mapped_column(String(64))
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(300))  # 이미지 출처
    usage_rights: Mapped[str] = mapped_column(String(300))  # 이용 권한·조건
    status: Mapped[AcceptedWorkStatus] = mapped_column(
        enum_column(AcceptedWorkStatus, "status"), default=AcceptedWorkStatus.ACTIVE
    )
    data_status: Mapped[CatalogDataStatus] = _data_status()
    # 촬영 품질: 해상도·흐림·밝기·화이트밸런스·종이 영역 검출 여부 등 (전처리 결과)
    quality: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    note: Mapped[str | None] = mapped_column(String(500))


class AcceptedWorkMetrics(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """OpenCV 정량 지표 (합격작 1장 × 전처리·지표 버전). 내부 전용.

    신뢰할 수 없는 지표는 값 대신 reliability에 사유를 남긴다 (임의의 정상 값으로 채우지 않음).
    """

    __tablename__ = "accepted_work_metrics"
    __table_args__ = (UniqueConstraint("accepted_work_id", "metrics_version"),)

    accepted_work_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accepted_works.id", ondelete="CASCADE")
    )
    metrics_version: Mapped[str] = mapped_column(String(40))
    status: Mapped[AnalysisRunStatus] = mapped_column(enum_column(AnalysisRunStatus, "status"))
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    reliability: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    extracted_at: Mapped[datetime | None]


class AcceptedWorkFeature(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Gemini가 합격작 1장에서 관찰한 미술적 특징 1개 (구조화 저장). 내부 전용."""

    __tablename__ = "accepted_work_features"
    __table_args__ = (
        Index("ix_accepted_work_features_work", "accepted_work_id", "analysis_version"),
        Index("ix_accepted_work_features_key", "feature_key"),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)", name="confidence_range"
        ),
    )

    accepted_work_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accepted_works.id", ondelete="CASCADE")
    )
    feature_key: Mapped[str] = mapped_column(String(80))  # 표준 키 (art_feature_taxonomy.key)
    category: Mapped[ArtFeatureCategory] = mapped_column(
        enum_column(ArtFeatureCategory, "category")
    )
    observed_text: Mapped[str] = mapped_column(String(1000))  # 모델이 쓴 원래 표현
    evidence: Mapped[str | None] = mapped_column(String(1000))  # 관찰 근거 (화면 위치 등)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    model: Mapped[str] = mapped_column(String(80))
    analysis_version: Mapped[str] = mapped_column(String(40))
    analyzed_at: Mapped[datetime]


class ExamCommonFeature(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """실기고사별 합격작 공통 특징 (자체 알고리즘이 개별 특징에서 계산). 내부 전용.

    frequency·sample_size는 실제 개별 작품 행에서 센 값이다 (LLM이 만든 수치를 쓰지 않음).
    """

    __tablename__ = "exam_common_features"
    __table_args__ = (
        UniqueConstraint("exam_id", "feature_key", "analysis_version"),
        CheckConstraint("frequency >= 0 AND frequency <= sample_size", name="frequency_range"),
        CheckConstraint("sample_size >= 0", name="sample_size_nonnegative"),
    )

    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("practical_exams.id", ondelete="CASCADE"))
    feature_key: Mapped[str] = mapped_column(String(80))
    category: Mapped[ArtFeatureCategory] = mapped_column(
        enum_column(ArtFeatureCategory, "category")
    )
    description: Mapped[str | None] = mapped_column(String(1000))
    observed_work_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(Uuid), server_default=text("'{}'::uuid[]")
    )
    frequency: Mapped[int] = mapped_column(Integer)
    sample_size: Mapped[int] = mapped_column(Integer)
    metric_distribution: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    evidence: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    model: Mapped[str | None] = mapped_column(String(80))
    analysis_version: Mapped[str] = mapped_column(String(40))
    computed_at: Mapped[datetime]


class TrendAnalysis(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """대학·실기 단위(또는 학과)별 연도 경향 통계 (수시·정시 통합). 내부 전용."""

    __tablename__ = "trend_analyses"
    __table_args__ = (Index("ix_trend_analyses_scope", "university_id", "unit_id"),)

    university_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("universities.id", ondelete="CASCADE")
    )
    unit_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("exam_units.id", ondelete="CASCADE")
    )
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("departments.id", ondelete="CASCADE")
    )
    years: Mapped[list[int]] = mapped_column(ARRAY(Integer), server_default=text("'{}'::int[]"))
    # 특징별 연도 빈도·지속/증감·표본 수·편향 경고 등
    stats: Mapped[dict[str, Any]] = mapped_column(JSONB)
    sample_size: Mapped[int] = mapped_column(Integer)
    analysis_version: Mapped[str] = mapped_column(String(40))
    computed_at: Mapped[datetime]


class TrendSummary(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """학생 화면에 보여 줄 경향 요약 (짧은 태그 + 한두 문장). 수치·그래프는 넣지 않는다.

    범위: unit_id·department_id 둘 다 NULL = 대학 전체(통합 실기), unit_id = 실기 단위·그룹,
    department_id = 학과. PUBLISHED만 학생에게 보인다.
    """

    __tablename__ = "trend_summaries"
    __table_args__ = (
        CheckConstraint("unit_id IS NULL OR department_id IS NULL", name="one_scope"),
        CheckConstraint("char_length(summary) <= 300", name="summary_length"),
        Index("ix_trend_summaries_scope", "university_id", "unit_id", "department_id", "status"),
    )

    university_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("universities.id", ondelete="CASCADE")
    )
    unit_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("exam_units.id", ondelete="CASCADE")
    )
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("departments.id", ondelete="CASCADE")
    )
    analysis_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("trend_analyses.id", ondelete="SET NULL")
    )
    tags: Mapped[list[str]] = mapped_column(
        ARRAY(String(30)), server_default=text("'{}'::varchar[]"), default=list
    )
    summary: Mapped[str] = mapped_column(String(300))
    status: Mapped[PublicationStatus] = mapped_column(
        enum_column(PublicationStatus, "status"), default=PublicationStatus.DRAFT
    )
    published_at: Mapped[datetime | None]


# ============================================================================ 3. 학생 응시 기록


class MockExamAttempt(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """학생의 실기 모의고사 응시 1회. 작품(artworks) 1개와 1:1.

    - 시작 시각·경과 시간은 작품 타이머 이벤트로 복원한다 (새로고침·기기 변경에도 유지).
    - 제출: 최종 완성작 사진(final_photo_id, 작품의 마지막 단계 사진)을 지정해야 한다.
      제한 시간을 넘겨도 제출할 수 있다 (over_time_limit 기록).
    - 같은 실기고사의 진행 중 응시는 학생당 1개 (이어서 진행).
    """

    __tablename__ = "mock_exam_attempts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["artwork_id", "owner_id"], ["artworks.id", "artworks.owner_id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["final_photo_id", "artwork_id"], ["artwork_photos.id", "artwork_photos.artwork_id"]
        ),
        UniqueConstraint("artwork_id"),
        Index(
            "uq_mock_exam_attempts_in_progress",
            "owner_id",
            "exam_id",
            unique=True,
            postgresql_where=text("status = 'IN_PROGRESS'"),
        ),
        Index("ix_mock_exam_attempts_owner", "owner_id", "status", "started_at"),
        CheckConstraint(
            "(status = 'SUBMITTED') = (submitted_at IS NOT NULL AND final_photo_id IS NOT NULL)",
            name="submitted_has_final",
        ),
        CheckConstraint(
            "elapsed_seconds IS NULL OR elapsed_seconds >= 0", name="elapsed_nonnegative"
        ),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"))
    exam_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("practical_exams.id", ondelete="RESTRICT")
    )
    artwork_id: Mapped[uuid.UUID]
    status: Mapped[MockExamAttemptStatus] = mapped_column(
        enum_column(MockExamAttemptStatus, "status"), default=MockExamAttemptStatus.IN_PROGRESS
    )
    started_at: Mapped[datetime]
    submitted_at: Mapped[datetime | None]
    ended_at: Mapped[datetime | None]  # 제출·포기 시각
    final_photo_id: Mapped[uuid.UUID | None]
    elapsed_seconds: Mapped[int | None] = mapped_column(Integer)  # 제출 시 작업 시간 (초)
    time_limit_minutes: Mapped[int | None] = mapped_column(Integer)  # 시작 당시 제한 시간
    over_time_limit: Mapped[bool] = mapped_column(Boolean, server_default=false(), default=False)


class MockExamInternalAnalysis(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """학생 완성작의 내부 분석 (정량 지표·미술적 특징·합격작 비교 계산). 학생 API에 노출 금지.

    1단계에서는 행을 만들지 않는다 (분석 기능 비활성화).
    """

    __tablename__ = "mock_exam_internal_analyses"
    __table_args__ = (Index("ix_mock_exam_internal_analyses_attempt", "attempt_id", "created_at"),)

    attempt_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mock_exam_attempts.id", ondelete="CASCADE")
    )
    photo_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("artwork_photos.id"))
    status: Mapped[AnalysisRunStatus] = mapped_column(enum_column(AnalysisRunStatus, "status"))
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    reliability: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    features: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    comparison: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    model: Mapped[str | None] = mapped_column(String(80))
    analysis_version: Mapped[str] = mapped_column(String(40))
    analyzed_at: Mapped[datetime | None]


class MockExamFeedback(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """학생에게 보여 줄 합격작 비교 피드백 (글만). 점수·유사도·수치는 저장하지 않는다."""

    __tablename__ = "mock_exam_feedbacks"
    __table_args__ = (Index("ix_mock_exam_feedbacks_attempt", "attempt_id", "status"),)

    attempt_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mock_exam_attempts.id", ondelete="CASCADE")
    )
    analysis_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("mock_exam_internal_analyses.id", ondelete="SET NULL")
    )
    common_traits: Mapped[str] = mapped_column(Text)  # 합격작들의 공통적인 특징
    similarities: Mapped[str] = mapped_column(Text)  # 내 작품과의 공통점
    differences: Mapped[str] = mapped_column(Text)  # 차이점
    suggestions: Mapped[str] = mapped_column(Text)  # 구체적인 개선 방향
    status: Mapped[PublicationStatus] = mapped_column(
        enum_column(PublicationStatus, "status"), default=PublicationStatus.DRAFT
    )
    published_at: Mapped[datetime | None]

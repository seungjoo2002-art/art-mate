"""실기 모의고사 API 스키마 (v1.4).

학생용 응답에는 **글과 입시 정보만** 담는다. 다음은 어떤 학생용 스키마에도 필드로 두지 않는다:
정량 지표(채도·명암 대비·경계선 밀도·엔트로피 등), 유사도·임베딩, 점수·합격 가능성·일치율·
백분위, 특징별 통계 분포, 표본 수, 분석 모델·버전. 이런 값은 `Admin*` 스키마(관리자 전용)에만 있다.
"""

import datetime as dt
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.enums import (
    AdmissionTrack,
    CatalogDataStatus,
    MockExamAttemptStatus,
    MockExamUnitKind,
    PracticalType,
)
from app.schemas.artworks import TimerRead
from app.schemas.fields import InputModel

# ============================================================================ 학생용: 카탈로그


class TrendText(BaseModel):
    """합격작 경향 (짧은 태그 + 한두 문장). 수치·그래프 없음."""

    tags: list[str] = Field(description="핵심 경향 태그 (예: 다양한 색채)")
    summary: str = Field(description="한두 문장 요약")
    is_demo: bool = Field(
        default=False,
        description="시연용 예시 문구 (실제 합격작 분석 결과 아님) → 화면에 '시연용 예시'",
    )
    basis: str | None = Field(
        default=None, description="근거 안내 (예: 글로컬캠퍼스 수시 합격작 기준)"
    )


class UniversityBrief(BaseModel):
    id: uuid.UUID
    slug: str = Field(description="대학 식별자 (v1.6.3 화면의 로고 매핑 키)")
    name: str
    campus: str | None
    logo_url: str | None = Field(description="공식 로고 (없으면 화면이 기본 아이콘)")


class UniversityCard(UniversityBrief):
    data_status: CatalogDataStatus = Field(
        description="VERIFIED 공식 확인 / UNVERIFIED 확인 전 후보 / DEMO 시연용 임시"
    )
    selection: Literal["UNIFIED", "UNITS"] = Field(
        description="UNIFIED: 통합 실기 → 학과 선택 생략 / UNITS: 학과·실기 그룹을 고름"
    )
    trend: TrendText | None = Field(
        description="대학 전체(통합 실기) 경향. 없으면 null → '합격작 경향 분석 준비 중'"
    )
    unit_trends_available: bool = Field(
        description="학과·실기 그룹별 경향이 있음 (학과 선택 화면에서 보여 줌)"
    )
    exam_data: Literal["AVAILABLE", "PREPARING"] = Field(
        description="응시할 수 있는 실기고사가 있음 / 실기고사 데이터 준비 중"
    )


class MockExamUnitRead(BaseModel):
    id: uuid.UUID
    kind: MockExamUnitKind = Field(
        description="DEPARTMENT 학과별 / GROUP 여러 학과 공동 / COLLEGE 학부 / UNIFIED 통합"
    )
    name: str
    description: str | None
    departments: list[str] = Field(description="이 실기고사를 보는 학과 이름")
    data_status: CatalogDataStatus
    trend: TrendText | None
    exam_count: int = Field(description="응시할 수 있는 실기고사 수")


class UniversityDetail(UniversityCard):
    units: list[MockExamUnitRead]


class PracticalExamCard(BaseModel):
    """실기 문제 카드. 확인되지 않은 항목은 null (임의로 채우지 않음)."""

    id: uuid.UUID = Field(description="실기고사 고유 ID")
    unit_id: uuid.UUID
    admission_year: int = Field(description="학년도")
    track: AdmissionTrack = Field(description="EARLY 수시 / REGULAR 정시")
    track_label: str
    practical_type: PracticalType | None
    practical_type_label: str | None
    title: str
    topic: str | None = Field(description="출제 주제")
    materials_text: str | None = Field(description="제시 소재")
    problem_image_url: str | None
    time_limit_minutes: int | None
    has_accepted_works: bool = Field(description="합격작 데이터 확보 여부 (개수·이미지는 비공개)")
    data_status: CatalogDataStatus
    student_notice: str | None = Field(
        default=None, description="자료 출처 안내 (예: 글로컬캠퍼스 자료를 시연용으로 연결)"
    )


class MaterialImage(BaseModel):
    id: uuid.UUID
    image_url: str
    caption: str | None


class UnitBrief(BaseModel):
    id: uuid.UUID
    kind: MockExamUnitKind
    name: str
    departments: list[str]


class PracticalExamDetail(PracticalExamCard):
    """실기 문제 상세. 시작 전에는 합격작 이미지·공통점 분석을 보여 주지 않는다."""

    university: UniversityBrief
    unit: UnitBrief
    prompt_text: str | None = Field(description="실기 문제 원문")
    conditions: str | None = Field(description="출제 조건")
    allowed_materials: str | None = Field(description="사용 가능 재료")
    paper_size: str | None = Field(description="용지 규격")
    materials: list[MaterialImage] = Field(description="제시 소재 이미지")
    source_note: str | None = Field(description="정보 출처 (VERIFIED일 때)")
    department: "SelectedDepartment | None" = Field(
        default=None, description="?department_id로 고른 학과 (이 실기고사에 연결된 경우만)"
    )


class SelectedDepartment(BaseModel):
    id: uuid.UUID
    name: str
    demo_mapping: bool = Field(description="이 학과와 실기고사의 연결이 시연용 (근거 미확인)")


# ============================================================================ 학생용: 선택 순서
# (v1.5)


class DepartmentChoice(BaseModel):
    """학과 선택지 (학과마다 독립). 같은 실기고사를 공유해도 각각 보여 준다."""

    id: uuid.UUID
    name: str
    trend: TrendText | None = Field(description="이 학과(또는 공통 실기 그룹)의 경향")
    years: list[int] = Field(
        description="응시할 수 있는 학년도 (비어 있으면 '실기고사 데이터 준비 중')"
    )


class Offering(BaseModel):
    """학년도 × 학과 × 수시·정시 → 실기 문제들 (백엔드가 실기고사 ID를 연결)."""

    department_id: uuid.UUID | None = Field(description="통합 실기면 null")
    admission_year: int
    track: AdmissionTrack
    track_label: str
    demo_mapping: bool
    exams: list[PracticalExamCard]


class UniversitySelection(BaseModel):
    """대학 → 학년도 → 학과 → 수시·정시 → 실기 문제 선택에 필요한 정보 한 번에."""

    university: UniversityCard
    years: list[int] = Field(description="실기고사가 있는 학년도 (최신순)")
    tracks: list[AdmissionTrack] = Field(
        description="화면에 보여 줄 전형 (데이터 없는 전형은 준비 중)"
    )
    departments: list[DepartmentChoice]
    offerings: list[Offering]


# ============================================================================ 학생용: 응시


class AttemptCreate(InputModel):
    exam_id: uuid.UUID = Field(description="응시할 실기고사 고유 ID")
    department_id: uuid.UUID | None = Field(
        default=None, description="고른 학과 (그 학년도에 이 실기고사와 연결된 학과여야 함)"
    )


class AttemptSubmit(InputModel):
    final_photo_id: uuid.UUID = Field(
        description="합격작 비교에 쓸 최종 완성작 (작품의 '완성' 단계 사진)"
    )


class ComparisonState(BaseModel):
    """합격작 비교 분석 상태 (v1.5). 수치·점수는 없다.

    PREPARING: 기능 꺼짐 / UNAVAILABLE: 이 실기고사는 합격작 분석이 아직 없음 /
    NOT_SUBMITTED: 제출 전 / CONSENT_REQUIRED: 외부 AI 전송 동의 필요(reason) /
    NOT_REQUESTED: 요청 가능 / QUEUED·RUNNING: 분석 중 / READY: 피드백 있음 /
    FAILED: 실패(reason, 다시 요청 가능) / STALE: 최종 완성작이 바뀜 (다시 요청)
    """

    enabled: bool
    status: Literal[
        "PREPARING",
        "UNAVAILABLE",
        "NOT_SUBMITTED",
        "CONSENT_REQUIRED",
        "NOT_REQUESTED",
        "QUEUED",
        "RUNNING",
        "READY",
        "FAILED",
        "STALE",
    ]
    reason: str | None = Field(default=None, description="동의·실패 사유 코드 (화면 안내용)")
    can_request: bool = False


class FeedbackPoint(BaseModel):
    """단계별 요약 항목 1개 (v1.7). 글만, 수치·특징 키 없음."""

    title: str
    description: str | None = Field(default=None, description="합격작 특징·유지할 강점 설명")
    observation: str | None = Field(default=None, description="학생 작품에서 보이는 근거")
    common_point: str | None = Field(default=None, description="합격작과 닮은 점 (잘한 점)")
    actions: list[str] = Field(default_factory=list, description="개선 행동 (더 좋아지려면)")


class FeedbackStep(BaseModel):
    keywords: list[str] = Field(
        default_factory=list,
        description="핵심 키워드. 새 결과는 AI 요약, 기존 결과는 분석된 특징 이름",
    )
    items: list[FeedbackPoint] = Field(
        default_factory=list, description="항목 (기존 결과는 빈 배열 → 기존 글로 표시)"
    )


class FeedbackImproveStep(FeedbackStep):
    strengths_to_keep: list[FeedbackPoint] = Field(default_factory=list)


class FeedbackSections(BaseModel):
    """v1.7 화면용 단계별 요약: 1 합격작 특징 · 2 잘한 점 · 3 더 좋아지려면."""

    traits: FeedbackStep
    strengths: FeedbackStep
    improve: FeedbackImproveStep


class FeedbackText(BaseModel):
    """합격작 비교 피드백 (글만). 공개(PUBLISHED)된 것만 학생에게 간다."""

    common_traits: str = Field(description="합격작들의 공통적인 특징")
    similarities: str = Field(description="내 작품과의 공통점")
    differences: str = Field(description="내 작품과의 차이점")
    suggestions: str = Field(description="구체적인 개선 방향")
    basis: str | None = Field(
        default=None, description="비교 기준 안내 (같은 실기고사 합격작, 자료 출처)"
    )
    sections: FeedbackSections | None = Field(
        default=None, description="v1.7 단계별 키워드·항목 (없으면 위 글만으로 표시)"
    )


class AttemptSummary(BaseModel):
    id: uuid.UUID
    status: MockExamAttemptStatus
    artwork_id: uuid.UUID = Field(description="연결된 작품 (아카이브·단계 사진·첨삭)")
    university: UniversityBrief
    unit_name: str
    department_name: str | None = Field(
        description="학생이 고른 학과 (화면에는 이 이름을 보여 준다)"
    )
    exam_id: uuid.UUID
    exam_title: str
    admission_year: int
    track: AdmissionTrack
    track_label: str
    exam_data_status: CatalogDataStatus
    started_at: dt.datetime
    submitted_at: dt.datetime | None
    elapsed_seconds: int | None = Field(description="제출한 응시의 작업 시간 (초)")
    time_limit_minutes: int | None
    over_time_limit: bool
    final_photo_id: uuid.UUID | None


class AttemptDetail(AttemptSummary):
    exam: PracticalExamDetail
    timer: TimerRead = Field(description="작품 타이머 (시작 시각 기준 복원)")
    comparison: ComparisonState
    feedback: FeedbackText | None = Field(description="공개된 비교 피드백 (현재 최종 완성작 기준)")


class ArtworkMockExam(BaseModel):
    """작품(아카이브) → 연결된 실기 모의고사 응시 (작품 상세 화면에서 보여 줌)."""

    attempt: AttemptSummary
    comparison: ComparisonState


# ============================================================================ 관리자 전용 (내부)


class AdminCommonFeature(BaseModel):
    feature_key: str
    category: str
    description: str | None
    observed_work_ids: list[uuid.UUID]
    frequency: int
    sample_size: int
    metric_distribution: dict[str, Any] | None
    confidence: float | None
    model: str | None
    analysis_version: str
    computed_at: dt.datetime


class AdminAcceptedWork(BaseModel):
    id: uuid.UUID
    original_filename: str | None
    status: str
    exclusion_reason: str | None
    rights_status: str
    analysis_status: str
    analysis_version: str | None
    analysis_error: str | None
    source: str
    source_campus: str | None
    quality: dict[str, Any] | None


class AdminExamInternal(BaseModel):
    """실기고사 1개의 내부 분석 현황 (관리자·개발자 검증용)."""

    exam_id: uuid.UUID
    data_status: CatalogDataStatus
    accepted_work_count: int
    excluded_work_count: int
    common_features: list[AdminCommonFeature]
    analysis_enabled: bool
    works: list[AdminAcceptedWork] = Field(default_factory=list)


class AdminExamAnalysis(BaseModel):
    exam_id: uuid.UUID
    university: str
    unit_name: str
    admission_year: int
    track: AdmissionTrack
    works_by_status: dict[str, int]
    analyzed: int
    failed: int
    reference_ready: bool


class AdminAiUsage(BaseModel):
    purpose: str
    model: str
    calls: int
    errors: int
    input_tokens: int
    output_tokens: int
    estimated_cost_usd: float
    avg_latency_ms: int


class AdminAnalysisOverview(BaseModel):
    """합격작 분석·학생 분석·외부 AI 사용량 (추정 비용은 단가표 기준, 실제 청구액 아님)."""

    analysis_version: str
    analysis_active: bool
    budget_usd: float
    spent_estimated_usd: float
    exams: list[AdminExamAnalysis]
    student_analyses: dict[str, int]
    usage: list[AdminAiUsage]


PracticalExamDetail.model_rebuild()

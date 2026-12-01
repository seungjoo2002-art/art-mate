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


class UniversityBrief(BaseModel):
    id: uuid.UUID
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


# ============================================================================ 학생용: 응시


class AttemptCreate(InputModel):
    exam_id: uuid.UUID = Field(description="응시할 실기고사 고유 ID")


class AttemptSubmit(InputModel):
    final_photo_id: uuid.UUID = Field(
        description="합격작 비교에 쓸 최종 완성작 (작품의 '완성' 단계 사진)"
    )


class ComparisonState(BaseModel):
    """합격작 비교 분석 영역. 1단계에서는 항상 enabled=false, status=PREPARING."""

    enabled: bool
    status: Literal["PREPARING", "READY"]


class FeedbackText(BaseModel):
    """합격작 비교 피드백 (글만). 공개(PUBLISHED)된 것만 학생에게 간다."""

    common_traits: str = Field(description="합격작들의 공통적인 특징")
    similarities: str = Field(description="내 작품과의 공통점")
    differences: str = Field(description="내 작품과의 차이점")
    suggestions: str = Field(description="구체적인 개선 방향")


class AttemptSummary(BaseModel):
    id: uuid.UUID
    status: MockExamAttemptStatus
    artwork_id: uuid.UUID = Field(description="연결된 작품 (아카이브·단계 사진·첨삭)")
    university: UniversityBrief
    unit_name: str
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
    feedback: FeedbackText | None = Field(description="공개된 비교 피드백 (1단계: 항상 null)")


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


class AdminExamInternal(BaseModel):
    """실기고사 1개의 내부 분석 현황 (관리자·개발자 검증용)."""

    exam_id: uuid.UUID
    data_status: CatalogDataStatus
    accepted_work_count: int
    excluded_work_count: int
    common_features: list[AdminCommonFeature]
    analysis_enabled: bool

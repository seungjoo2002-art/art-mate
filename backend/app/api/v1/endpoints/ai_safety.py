"""v1.6.1 AI 결과 신고·안전 검토 (OpenAI Under-18 API guidance: reporting·escalation).

- 학생: 자기 AI 결과(첨삭 정리·성장·AI 수정본·합격작 비교)를 신고한다. 하루 10건까지.
- 운영자(ADMIN): 자동 감지·학생 신고 목록을 보고 처리 완료로 바꾼다. 내용 원문은 저장하지 않는다.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, true

from app.api.deps import DbSession, require_user_types
from app.api.responses import AUTH_ERRORS, error_responses
from app.core import timezone as clock
from app.core.exceptions import NotFoundError, RateLimitedError, UnprocessableError
from app.models.ai_safety import AiSafetyReport
from app.models.enums import (
    AiSafetyReason,
    AiSafetySource,
    AiSafetyStatus,
    AiSafetyTarget,
    UserType,
)
from app.models.profile import Profile
from app.schemas.common import Page, PaginationQuery
from app.schemas.fields import InputModel
from app.services.notifications import NotificationService

router = APIRouter(tags=["ai-safety"])

Student = Annotated[Profile, Depends(require_user_types(UserType.STUDENT))]
SystemAdmin = Annotated[Profile, Depends(require_user_types(UserType.ADMIN))]

USER_DAILY_REPORTS = 10
USER_REASONS = (
    AiSafetyReason.INAPPROPRIATE,
    AiSafetyReason.HARMFUL,
    AiSafetyReason.WRONG,
    AiSafetyReason.OTHER,
)


class AiSafetyReportCreate(InputModel):
    target_type: AiSafetyTarget = Field(description="신고 대상 종류 (JOB 제외)")
    target_id: uuid.UUID = Field(description="대상 id (요약·리포트·수정본·응시)")
    reason: AiSafetyReason = Field(description="INAPPROPRIATE / HARMFUL / WRONG / OTHER")
    note: str | None = Field(default=None, max_length=500)


class AiSafetyReportRead(BaseModel):
    id: uuid.UUID
    source: AiSafetySource
    target_type: AiSafetyTarget
    target_id: uuid.UUID | None
    reason: AiSafetyReason
    status: AiSafetyStatus
    created_at: datetime

    model_config = {"from_attributes": True}


class AiSafetyReportAdminRead(AiSafetyReportRead):
    user_id: uuid.UUID
    job_id: uuid.UUID | None
    categories: list[str]
    note: str | None
    resolved_at: datetime | None
    resolution_note: str | None


class AiSafetyResolve(InputModel):
    resolution_note: str | None = Field(default=None, max_length=500)


class AiSafetyStatusUpdate(InputModel):
    status: AiSafetyStatus = Field(
        description="OPEN(접수) / IN_REVIEW(검토 중) / RESOLVED(처리 완료)"
    )
    resolution_note: str | None = Field(default=None, max_length=500)


@router.post(
    "/ai-safety-reports",
    summary="AI 결과 신고 (학생)",
    status_code=status.HTTP_201_CREATED,
    responses=AUTH_ERRORS | error_responses(422, 429),
)
async def report_ai_result(
    data: AiSafetyReportCreate, owner: Student, session: DbSession
) -> AiSafetyReportRead:
    if data.target_type == AiSafetyTarget.JOB or data.reason not in USER_REASONS:
        raise UnprocessableError("Choose a report target and reason")
    day_start, _ = clock.local_day_bounds(clock.local_today())
    count = await session.scalar(
        select(func.count())
        .select_from(AiSafetyReport)
        .where(
            AiSafetyReport.user_id == owner.id,
            AiSafetyReport.source == AiSafetySource.USER,
            AiSafetyReport.created_at >= day_start,
        )
    )
    if (count or 0) >= USER_DAILY_REPORTS:
        raise RateLimitedError("Too many reports today")
    report = AiSafetyReport(
        id=uuid.uuid4(),
        user_id=owner.id,
        source=AiSafetySource.USER,
        target_type=data.target_type,
        target_id=data.target_id,
        reason=data.reason,
        categories=[],
        note=(data.note or "").strip() or None,
        status=AiSafetyStatus.OPEN,
    )
    session.add(report)
    await session.flush()
    await NotificationService(session).ai_safety_report(
        report.id, high_risk=data.reason == AiSafetyReason.HARMFUL
    )
    await session.commit()
    await session.refresh(report)
    return AiSafetyReportRead.model_validate(report)


@router.get(
    "/admin/ai-safety-reports",
    summary="AI 안전 신고 목록 (ADMIN)",
    responses=AUTH_ERRORS,
)
async def list_ai_safety_reports(
    _: SystemAdmin,
    session: DbSession,
    pagination: PaginationQuery,
    report_status: Annotated[
        AiSafetyStatus | None, Query(alias="status", description="비우면 전체")
    ] = None,
) -> Page[AiSafetyReportAdminRead]:
    where = AiSafetyReport.status == report_status if report_status else true()
    total = await session.scalar(select(func.count()).select_from(AiSafetyReport).where(where))
    rows = (
        await session.execute(
            select(AiSafetyReport)
            .where(where)
            .order_by(AiSafetyReport.created_at.desc())
            .limit(pagination.limit)
            .offset(pagination.offset)
        )
    ).scalars()
    return Page(
        items=[AiSafetyReportAdminRead.model_validate(r) for r in rows],
        total=total or 0,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get(
    "/admin/ai-safety-reports/{report_id}",
    summary="AI 안전 신고 상세 (ADMIN)",
    responses=AUTH_ERRORS | error_responses(404),
)
async def get_ai_safety_report(
    report_id: uuid.UUID, _: SystemAdmin, session: DbSession
) -> AiSafetyReportAdminRead:
    report = await session.get(AiSafetyReport, report_id)
    if report is None:
        raise NotFoundError("Report not found")
    return AiSafetyReportAdminRead.model_validate(report)


@router.patch(
    "/admin/ai-safety-reports/{report_id}",
    summary="AI 안전 신고 상태 변경 (ADMIN): 접수 → 검토 중 → 처리 완료",
    responses=AUTH_ERRORS | error_responses(404),
)
async def update_ai_safety_report(
    report_id: uuid.UUID, data: AiSafetyStatusUpdate, _: SystemAdmin, session: DbSession
) -> AiSafetyReportAdminRead:
    report = await session.get(AiSafetyReport, report_id, with_for_update=True)
    if report is None:
        raise NotFoundError("Report not found")
    report.status = data.status
    if data.resolution_note is not None:
        report.resolution_note = data.resolution_note.strip() or None
    report.resolved_at = clock.utc_now() if data.status == AiSafetyStatus.RESOLVED else None
    await session.commit()
    await session.refresh(report)
    return AiSafetyReportAdminRead.model_validate(report)


@router.post(
    "/admin/ai-safety-reports/{report_id}/resolve",
    summary="AI 안전 신고 처리 완료 (ADMIN)",
    responses=AUTH_ERRORS | error_responses(404),
)
async def resolve_ai_safety_report(
    report_id: uuid.UUID, data: AiSafetyResolve, _: SystemAdmin, session: DbSession
) -> AiSafetyReportAdminRead:
    report = await session.get(AiSafetyReport, report_id, with_for_update=True)
    if report is None:
        raise NotFoundError("Report not found")
    report.status = AiSafetyStatus.RESOLVED
    report.resolved_at = clock.utc_now()
    report.resolution_note = data.resolution_note
    await session.commit()
    await session.refresh(report)
    return AiSafetyReportAdminRead.model_validate(report)

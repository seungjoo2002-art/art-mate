"""실기 모의고사 API (v1.4, 1단계).

학생: 대학 목록·검색 → 대학 상세(실기 단위) → 실기 문제 목록 → 실기 문제 상세 → 응시 시작 →
(기존 작품 API로 단계 사진 업로드·타이머 일시정지/재개) → 완성작 제출 → 기록 조회.
응답에는 글과 입시 정보만 있다 (정량 지표·점수·유사도 없음).

관리자(ADMIN): 실기고사별 내부 분석 현황 (`/admin/mock-exams/...`).
합격작 비교 분석은 1단계에서 실행하지 않는다 (분석 API 없음).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import AppSettings, DbSession, OptionalStorage, require_user_types
from app.api.responses import AUTH_ERRORS, error_responses
from app.core.security import CurrentUser
from app.models.enums import MockExamAttemptStatus, UserType
from app.models.profile import Profile
from app.schemas.mock_exams import (
    AdminExamInternal,
    AttemptCreate,
    AttemptDetail,
    AttemptSubmit,
    AttemptSummary,
    PracticalExamCard,
    PracticalExamDetail,
    UniversityCard,
    UniversityDetail,
)
from app.services.mock_exams import MockExamService

router = APIRouter(prefix="/mock-exams", tags=["mock-exams"])
admin = APIRouter(prefix="/admin/mock-exams", tags=["mock-exams-admin"])

Student = Annotated[Profile, Depends(require_user_types(UserType.STUDENT))]
SystemAdmin = Annotated[Profile, Depends(require_user_types(UserType.ADMIN))]
READ_ERRORS = AUTH_ERRORS | error_responses(404)
WRITE_ERRORS = AUTH_ERRORS | error_responses(404, 409, 422)


@router.get("/universities", summary="대학 목록·검색", responses=AUTH_ERRORS)
async def list_universities(
    _: Student,
    session: DbSession,
    settings: AppSettings,
    q: Annotated[str | None, Query(max_length=50, description="대학명 검색 (공백 무시)")] = None,
) -> list[UniversityCard]:
    return await MockExamService(session, settings).list_universities(q)


@router.get("/universities/{university_id}", summary="대학 상세·실기 단위", responses=READ_ERRORS)
async def get_university(
    university_id: uuid.UUID, _: Student, session: DbSession, settings: AppSettings
) -> UniversityDetail:
    return await MockExamService(session, settings).get_university(university_id)


@router.get(
    "/units/{unit_id}/practical-exams", summary="실기 단위의 실기 문제 목록", responses=READ_ERRORS
)
async def list_unit_exams(
    unit_id: uuid.UUID, _: Student, session: DbSession, settings: AppSettings
) -> list[PracticalExamCard]:
    return await MockExamService(session, settings).list_unit_exams(unit_id)


@router.get("/practical-exams/{exam_id}", summary="실기 문제 상세", responses=READ_ERRORS)
async def get_exam(
    exam_id: uuid.UUID, _: Student, session: DbSession, settings: AppSettings
) -> PracticalExamDetail:
    return await MockExamService(session, settings).get_exam(exam_id)


@router.post(
    "/attempts",
    summary="실기 모의고사 시작",
    description="작품(MOCK_EXAM, 단계: 스케치·중간·완성)을 만들고 타이머를 시작한다. "
    "같은 실기고사의 "
    "진행 중 응시가 있으면 새로 만들지 않고 그 응시를 200으로 돌려준다 (이어서 진행).",
    status_code=status.HTTP_201_CREATED,
    responses=WRITE_ERRORS,
)
async def start_attempt(
    data: AttemptCreate,
    owner: Student,
    response: Response,
    session: DbSession,
    settings: AppSettings,
    storage: OptionalStorage,
) -> AttemptDetail:
    detail, created = await MockExamService(session, settings, storage).start(owner, data.exam_id)
    if not created:
        response.status_code = status.HTTP_200_OK
    return detail


@router.get("/attempts", summary="내 응시 기록", responses=AUTH_ERRORS)
async def list_attempts(
    owner: Student,
    session: DbSession,
    settings: AppSettings,
    attempt_status: Annotated[
        MockExamAttemptStatus | None, Query(alias="status", description="IN_PROGRESS·SUBMITTED")
    ] = None,
) -> list[AttemptSummary]:
    return await MockExamService(session, settings).list_mine(owner, attempt_status)


@router.get("/attempts/{attempt_id}", summary="응시 상세", responses=READ_ERRORS)
async def get_attempt(
    attempt_id: uuid.UUID, owner: Student, session: DbSession, settings: AppSettings
) -> AttemptDetail:
    return await MockExamService(session, settings).get(owner, attempt_id)


@router.post(
    "/attempts/{attempt_id}/submit",
    summary="완성작 제출",
    description="최종 완성작(완성 단계 사진)을 지정해 제출한다. 제한 시간을 넘겨도 제출할 수 있다. "
    "타이머를 멈추고 작품을 완료 처리한다. 합격작 비교 분석은 요청하지 않는다 (1단계).",
    responses=WRITE_ERRORS,
)
async def submit_attempt(
    attempt_id: uuid.UUID,
    data: AttemptSubmit,
    owner: Student,
    user: CurrentUser,
    session: DbSession,
    settings: AppSettings,
    storage: OptionalStorage,
) -> AttemptDetail:
    return await MockExamService(session, settings, storage).submit(
        owner, attempt_id, data.final_photo_id, user.access_token
    )


@router.delete(
    "/attempts/{attempt_id}",
    summary="진행 중 응시 취소 (작품 삭제)",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=WRITE_ERRORS,
)
async def abandon_attempt(
    attempt_id: uuid.UUID,
    owner: Student,
    user: CurrentUser,
    session: DbSession,
    settings: AppSettings,
    storage: OptionalStorage,
) -> None:
    await MockExamService(session, settings, storage).abandon(owner, attempt_id, user.access_token)


@admin.get(
    "/practical-exams/{exam_id}/internal",
    summary="실기고사 내부 분석 현황 (ADMIN)",
    responses=READ_ERRORS,
)
async def exam_internal(
    exam_id: uuid.UUID, _: SystemAdmin, session: DbSession, settings: AppSettings
) -> AdminExamInternal:
    return await MockExamService(session, settings).admin_exam_internal(exam_id)

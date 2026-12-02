"""실기 모의고사 API (v1.4, 1단계).

학생: 대학 목록·검색 → 대학 상세(실기 단위) → 실기 문제 목록 → 실기 문제 상세 → 응시 시작 →
(기존 작품 API로 단계 사진 업로드·타이머 일시정지/재개) → 완성작 제출 → 기록 조회.
응답에는 글과 입시 정보만 있다 (정량 지표·점수·유사도 없음).

관리자(ADMIN): 실기고사별 내부 분석 현황 (`/admin/mock-exams/...`).
합격작 비교 분석은 1단계에서 실행하지 않는다 (분석 API 없음).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response, status

from app.api.deps import AppSettings, DbSession, OptionalStorage, require_user_types
from app.api.responses import AUTH_ERRORS, error_responses
from app.core.security import CurrentUser
from app.models.enums import MockExamAttemptStatus, UserType
from app.models.profile import Profile
from app.schemas.mock_exams import (
    AdminAnalysisOverview,
    AdminExamInternal,
    ArtworkMockExam,
    AttemptCreate,
    AttemptDetail,
    AttemptSubmit,
    AttemptSummary,
    ComparisonState,
    PracticalExamCard,
    PracticalExamDetail,
    UniversityCard,
    UniversityDetail,
    UniversitySelection,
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
    "/universities/{university_id}/selection",
    summary="선택 순서용 정보 (학년도 → 학과 → 수시·정시 → 실기 문제)",
    description="학과는 각각 독립 선택지다. 여러 학과가 같은 실기고사를 공유하면 "
    "offerings에서 같은 실기고사 ID로 연결된다 (학년도별). "
    "실기고사가 없는 대학·학과는 years가 비어 있다 → '준비 중'.",
    responses=READ_ERRORS,
)
async def get_selection(
    university_id: uuid.UUID, _: Student, session: DbSession, settings: AppSettings
) -> UniversitySelection:
    return await MockExamService(session, settings).get_selection(university_id)


@router.get(
    "/units/{unit_id}/practical-exams", summary="실기 단위의 실기 문제 목록", responses=READ_ERRORS
)
async def list_unit_exams(
    unit_id: uuid.UUID, _: Student, session: DbSession, settings: AppSettings
) -> list[PracticalExamCard]:
    return await MockExamService(session, settings).list_unit_exams(unit_id)


@router.get("/practical-exams/{exam_id}", summary="실기 문제 상세", responses=READ_ERRORS)
async def get_exam(
    exam_id: uuid.UUID,
    _: Student,
    session: DbSession,
    settings: AppSettings,
    department_id: Annotated[
        uuid.UUID | None, Query(description="고른 학과 (이 실기고사와 연결된 학과만, 아니면 422)")
    ] = None,
) -> PracticalExamDetail:
    return await MockExamService(session, settings).get_exam(exam_id, department_id)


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
    detail, created = await MockExamService(session, settings, storage).start(
        owner, data.exam_id, data.department_id
    )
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
    attempt_id: uuid.UUID,
    owner: Student,
    session: DbSession,
    settings: AppSettings,
    request: Request,
    background: BackgroundTasks,
) -> AttemptDetail:
    detail = await MockExamService(session, settings).get(owner, attempt_id)
    # v1.6.2 분석 대기 중에 화면이 상태를 확인하면: 오래 대기한 작업이 있을 때 Worker 재요청
    if detail.comparison.status in ("QUEUED", "RUNNING"):
        state = request.app.state
        if getattr(state, "worker_dispatcher", None) is not None:
            from app.services.worker_dispatch import sweep_with_new_session

            background.add_task(sweep_with_new_session, state)
    return detail


@router.post(
    "/attempts/{attempt_id}/submit",
    summary="완성작 제출",
    description="최종 완성작(완성 단계 사진)을 지정해 제출한다. 제한 시간을 넘겨도 제출할 수 있다. "
    "타이머를 멈추고 작품을 완료 처리한다. 합격작 비교 분석은 따로 요청한다 "
    "(POST /attempts/{id}/analysis, 외부 AI 전송 동의 필요).",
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


@router.post(
    "/attempts/{attempt_id}/analysis",
    summary="합격작 비교 분석 요청",
    description="제출한 최종 완성작을 같은 실기고사 합격작과 비교한 글 피드백을 만든다 "
    "(Worker 처리). MOCK_EXAM_COMPARISON 동의가 필요하다. 같은 사진으로 이미 분석 중이거나 "
    "결과가 있으면 새로 만들지 않고 현재 상태를 돌려준다 (중복 호출 방지). "
    "실패한 뒤에는 다시 요청할 수 있다.",
    responses=WRITE_ERRORS,
)
async def request_analysis(
    attempt_id: uuid.UUID,
    owner: Student,
    user: CurrentUser,
    session: DbSession,
    settings: AppSettings,
    storage: OptionalStorage,
    request: Request,
    background: BackgroundTasks,
) -> ComparisonState:
    state = await MockExamService(session, settings, storage).request_analysis(
        owner, attempt_id, user.access_token
    )
    # v1.6.2 큐에 넣은 즉시 처리: API 서버에서 바로(선택) 또는 Worker 실행 요청
    # (이전에는 5분 주기 점검까지 기다렸다)
    if state.status == "QUEUED":
        from app.services.inline_worker import inline_enabled, run_inline_mock_exam

        if inline_enabled(settings):
            background.add_task(run_inline_mock_exam, request.app.state)
        else:
            dispatcher = getattr(request.app.state, "worker_dispatcher", None)
            if dispatcher is not None:
                background.add_task(dispatcher.notify, settings, "mock_exam_analyze")
    return state


@router.get(
    "/artworks/{artwork_id}",
    summary="작품에 연결된 실기 모의고사 (아카이브 작품 상세용)",
    responses=READ_ERRORS,
)
async def artwork_attempt(
    artwork_id: uuid.UUID, owner: Student, session: DbSession, settings: AppSettings
) -> ArtworkMockExam:
    return await MockExamService(session, settings).for_artwork(owner, artwork_id)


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


@admin.get(
    "/analysis",
    summary="합격작 분석·외부 AI 사용량 현황 (ADMIN)",
    description="실기고사별 합격작 분석 상태, 학생 분석 상태, 외부 AI 호출 수·토큰·추정 비용 합계.",
    responses=AUTH_ERRORS,
)
async def analysis_overview(
    _: SystemAdmin, session: DbSession, settings: AppSettings
) -> AdminAnalysisOverview:
    return await MockExamService(session, settings).admin_analysis_overview()

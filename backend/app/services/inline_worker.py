"""v1.6.2 실기 모의고사 합격작 비교를 API 서버(Render)에서 바로 처리하는 선택 기능.

측정(2026-12-02 운영): 요청 → GitHub Actions Worker 시작까지 약 20초(즉시 디스패치 기준)가
매번 더해진다. `MOCK_EXAM_INLINE_ON_API=true`이고 API 서버에 `OPENAI_API_KEY`가 있으면 분석 요청
직후 같은 프로세스에서 그 작업을 처리한다 (AI 응답 대기가 대부분, 무료 인스턴스 가능, 동시 2건).

- 기본 꺼짐: 운영 결정이 필요하다 (키를 API 서버에도 두게 됨).
- 같은 큐·같은 규칙(SKIP LOCKED 선점, 동의·사진 재확인, Moderation, 비용 상한)의 JobRunner.
- 서버가 재시작되면 작업 lease가 만료된 뒤 GitHub Actions Worker가 이어받는다 (대기 작업 재요청).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.core.config import Settings
from app.models.enums import AiJobType

logger = logging.getLogger(__name__)

INLINE_SLOTS = 2


def inline_enabled(settings: Settings) -> bool:
    key = settings.openai_api_key
    return (
        settings.mock_exam_inline_on_api
        and settings.mock_exam_analysis_active
        and settings.mock_exam_provider == "openai"
        and key is not None
        and bool(key.get_secret_value())
    )


def _runner(state: Any) -> Any:
    runner = getattr(state, "inline_mock_runner", None)
    if runner is not None:
        return runner
    from app.integrations.ai.safety import ModeratedVision, Moderator
    from app.integrations.supabase.storage import HttpSignedUrlFetcher
    from app.mock_exam_analysis.openai_vision import build_vision
    from app.worker.runner import JobRunner

    settings: Settings = state.settings
    runner = JobRunner(
        state.database,
        settings,
        stt=None,
        llm=None,
        fetcher=HttpSignedUrlFetcher(timeout=settings.storage_timeout_seconds * 6),
        worker_id="api-inline",
        job_types=frozenset({AiJobType.MOCK_EXAM_ANALYZE}),
        mock_exam_vision=ModeratedVision(build_vision(settings), Moderator(settings)),
    )
    state.inline_mock_runner = runner
    state.inline_mock_slots = asyncio.Semaphore(INLINE_SLOTS)
    return runner


async def run_inline_mock_exam(state: Any) -> bool:
    """대기 중인 합격작 비교 작업 1건을 이 프로세스에서 처리 (응답을 보낸 뒤 BackgroundTasks)."""
    try:
        runner = _runner(state)
        async with state.inline_mock_slots:
            return bool(await runner.run_once())
    except Exception:  # 실패해도 작업은 큐에 남고 Worker가 처리한다
        logger.exception("inline mock exam processing failed")
        return False

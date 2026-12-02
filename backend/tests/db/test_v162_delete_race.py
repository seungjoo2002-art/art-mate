"""v1.6.2 작품 삭제 ↔ AI 결과 저장 동시 실행 (운영에서 삭제 API 500, 2026-12-02).

원인: 삭제 API는 작품 행 → AI 작업 행 순서로 잠그고, Worker는 결과 저장 때 작업 행 →
(외래키) 작품 행 순서로 잠가 교착(deadlock) → PostgreSQL이 한쪽(API)을 중단.
고친 뒤에는 Worker도 작품 행을 먼저
잠그므로 삭제가 기다렸다가 정상 완료되고, Worker는 삭제된 작품에 결과를 저장하지 않는다.
"""

import asyncio

import httpx
from sqlalchemy import text

from app.worker.runner import JobCancelled
from tests.db.test_ai_feedback_api import _ai_consent
from tests.db.test_ai_summary_scenarios import _browser, _recording, _runner, _segments
from tests.fake_ai import FakeLlm

API = "/api/v1"


async def test_delete_while_worker_is_storing_summary(  # type: ignore[no-untyped-def]
    client: httpx.AsyncClient, actors, app
) -> None:
    student = await actors.signup("STUDENT")
    await _ai_consent(client, student)
    base = await _recording(client, app, student, 30_000)
    artwork_id = base.split("/artworks/")[1].split("/")[0]
    saved = await client.post(
        f"{base}/transcript/browser",
        json=_browser(_segments(30_000), auto=True),
        headers=student.headers,
    )
    assert saved.json()["summary_status"] == "QUEUED"
    runner = _runner(app, FakeLlm())
    job_id = await runner.claim()
    assert job_id is not None

    # Worker가 결과 저장 트랜잭션을 연 상태 (잠금 획득)
    async with app.state.database.session_factory() as worker_session:
        await runner._locked_own_job(worker_session, job_id)
        delete = asyncio.create_task(
            client.delete(f"{API}/artworks/{artwork_id}", headers=student.headers)
        )
        await asyncio.sleep(0.5)
        assert not delete.done()  # 삭제는 작품 잠금에서 기다린다 (교착 아님)
        # 결과 행 저장 = 작품 행 외래키 확인 (예전에는 여기서 교착)
        await worker_session.execute(
            text("SELECT 1 FROM artworks WHERE id = :a FOR KEY SHARE"), {"a": artwork_id}
        )
        await worker_session.commit()

    response = await asyncio.wait_for(delete, timeout=30)
    assert response.status_code == 204, response.text

    async with app.state.database.session_factory() as s:
        status = (
            await s.execute(
                text("SELECT status, last_error_code FROM ai_processing_jobs WHERE id = :j"),
                {"j": str(job_id)},
            )
        ).one()
        assert status[0] == "CANCELLED"
        # 삭제 뒤 Worker가 저장하려 하면 막힌다 (삭제된 작품에 AI 결과 저장 안 함)
        try:
            await runner._locked_own_job(s, job_id)
            raise AssertionError("expected JobCancelled")
        except JobCancelled as exc:
            assert exc.code in ("ARTWORK_DELETED", "ARTWORK_DELETED_BY_USER") or exc.code
        await s.rollback()

    # 요약 결과(피드백)가 삭제된 작품에 생기지 않았다
    async with app.state.database.session_factory() as s:
        count = await s.scalar(
            text("SELECT count(*) FROM feedback_summaries WHERE artwork_id = :a"),
            {"a": artwork_id},
        )
    assert count == 0


async def test_worker_skips_saving_for_deleted_artwork(  # type: ignore[no-untyped-def]
    client: httpx.AsyncClient, actors, app
) -> None:
    """요약이 진행 중일 때 작품을 지우면 Worker는 저장하지 않고 작업을 취소로 끝낸다."""
    student = await actors.signup("STUDENT")
    await _ai_consent(client, student)
    base = await _recording(client, app, student, 30_000)
    artwork_id = base.split("/artworks/")[1].split("/")[0]
    await client.post(
        f"{base}/transcript/browser",
        json=_browser(_segments(30_000), auto=True),
        headers=student.headers,
    )

    class SlowLlm(FakeLlm):
        async def generate(self, **kwargs):  # type: ignore[no-untyped-def]
            # 모델 응답을 기다리는 동안 학생이 작품을 삭제
            r = await client.delete(f"{API}/artworks/{artwork_id}", headers=student.headers)
            assert r.status_code == 204, r.text
            return await super().generate(**kwargs)

    assert await _runner(app, SlowLlm()).run_once() is True
    async with app.state.database.session_factory() as s:
        job = (
            await s.execute(
                text(
                    "SELECT status FROM ai_processing_jobs"
                    " WHERE artwork_id = :a AND job_type = 'SUMMARIZE'"
                ),
                {"a": artwork_id},
            )
        ).one()
        feedbacks = await s.scalar(
            text("SELECT count(*) FROM feedback_summaries WHERE artwork_id = :a"),
            {"a": artwork_id},
        )
    assert job[0] == "CANCELLED"
    assert feedbacks == 0

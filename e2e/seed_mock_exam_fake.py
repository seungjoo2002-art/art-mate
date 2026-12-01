"""E2E DB 전용: 합격작 분석 기준 데이터를 가짜 Gemini(FakeVision)로 만든다 (실제 호출·비용 없음).

실제 합격작 이미지(backend/data/mock_exam/private, git 제외)를 같은 파이프라인으로 등록·전처리·OpenCV
분석하고, Gemini 자리만 결정적 가짜 응답을 쓴다. 경향 근거 문구에 '가짜 분석'을 적어 실제 결과와
헷갈리지 않게 한다. 운영·개발 DB에 쓰지 않는다 (DB 이름에 e2e가 없으면 거부).

    cd backend
    ENV_FILE= APP_ENV=test DATABASE_URL=postgresql://postgres@127.0.0.1:55432/artmate_e2e \\
      uv run python ../e2e/seed_mock_exam_fake.py
"""

import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.getcwd())

from app.core.config import get_settings  # noqa: E402
from app.db.session import create_database  # noqa: E402
from app.mock_exam_analysis.store import PrivateStore  # noqa: E402
from app.services.mock_exam_analysis import AcceptedWorkPipeline  # noqa: E402
from tests.fake_ai import FakeVision  # noqa: E402

UNIT = "공통 실기 그룹 (산업·실내·패션·조형예술)"
MANIFEST = Path("data/mock_exam/private/accepted_works.json")


async def main() -> None:
    settings = get_settings()
    url = settings.database_url.get_secret_value() if settings.database_url else ""
    if "e2e" not in url.rsplit("/", 1)[-1]:
        raise SystemExit("E2E DB(이름에 e2e)에서만 실행한다")
    settings = settings.model_copy(update={"gemini_api_key": "e2e-fake"})
    database = create_database(settings)
    assert database is not None
    pipe = AcceptedWorkPipeline(
        database.session_factory, settings,
        PrivateStore("data/mock_exam/private/store-e2e"), FakeVision(),
    )
    try:
        print(await pipe.register(json.loads(MANIFEST.read_text(encoding="utf-8")), MANIFEST.parent))
        async with pipe.sf() as s:
            exams = [
                await pipe.resolve_exam(
                    s,
                    {"university_slug": "konkuk", "unit_name": UNIT, "admission_year": y,
                     "track": "EARLY", "exam_title": "수시 공통 실기"},
                )
                for y in (2024, 2025)
            ]
        model = settings.mock_exam_model("accepted")
        for exam in exams:
            await pipe.discover(exam.id, model)
            print(await pipe.analyze_exam(exam.id, model))
            await pipe.aggregate_exam(exam.id, model)
        r = await pipe.build_trend(
            "konkuk", UNIT, model, settings.mock_exam_model("trend"),
            basis="E2E 가짜 분석(테스트 DB) — 실제 합격작 경향 아님", publish=True,
        )
        print(r["summary"])
    finally:
        await database.dispose()


asyncio.run(main())

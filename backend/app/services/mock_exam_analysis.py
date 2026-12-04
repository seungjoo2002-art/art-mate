"""실기 모의고사 합격작 분석 파이프라인 (v1.5): 등록 → 전처리·OpenCV → Gemini → 자체 통계 → 경향 →
학생 비교.

실행 위치
- 합격작 등록·분석·집계·경향: 관리자 CLI(`scripts/mock_exam_analyze.py`). 작품마다 커밋해 중단해도
이어서 실행.
- 학생 비교 분석: Worker 작업(MOCK_EXAM_ANALYZE). API 서버는 작업만 만든다.

중복 호출 방지
- 합격작: 같은 이미지(sha256)·같은 분석 버전·같은 모델의 특징 행이 있으면 다시 호출하지 않는다.
- 학생: (응시, 사진, 분석 버전)당 진행 중 작업 1개 + 같은 사진의 공개 피드백이 있으면 새로 만들지
않는다.

비용: 모든 외부 호출을 mock_exam_ai_calls에 기록하고, 누적 추정 비용이 MOCK_EXAM_BUDGET_USD 이상이면
새 호출을 하지 않는다 (BudgetExceeded).
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import timezone as clock
from app.core.config import Settings
from app.integrations.ai.gemini import LlmError
from app.mock_exam_analysis import aggregate, imaging, metrics, prompts
from app.mock_exam_analysis.gemini_vision import VisionLlm, VisionResponse, estimate_cost
from app.mock_exam_analysis.store import PrivateStore
from app.mock_exam_analysis.taxonomy import BY_KEY, FEATURES, TAXONOMY_VERSION
from app.models.enums import (
    AcceptedWorkStatus,
    AdmissionTrack,
    AnalysisRunStatus,
    ArtFeatureCategory,
    CatalogDataStatus,
    FeatureObservation,
    MockExamAiPurpose,
    PublicationStatus,
    RightsStatus,
)
from app.models.mock_exam import (
    AcceptedWork,
    AcceptedWorkFeature,
    AcceptedWorkMetrics,
    ArtFeatureTaxonomy,
    ExamCommonFeature,
    ExamUnit,
    MockExamAiCall,
    MockExamAttempt,
    MockExamFeedback,
    MockExamInternalAnalysis,
    PracticalExam,
    TrendAnalysis,
    TrendSummary,
    University,
)
from app.services.mock_exam_feedback_view import FEEDBACK_SECTIONS_KEY

logger = logging.getLogger(__name__)

EXAM_METRICS_KEY = "_exam_metrics"  # exam_common_features에 실기고사 전체 지표 분포를 담는 행
CAPTION_BAND = 0.05  # 출처 캡션이 있는 합격작 아래 띠


class BudgetExceeded(Exception):
    pass


class QuotaExhausted(Exception):
    """무료 할당량(하루 한도 등)이 끝남 → 멈추고 다음 실행에서 이어 간다 (유료로 바꾸지 않음)."""

    def __init__(self, model: str, quota_id: str | None, retry_after: float | None) -> None:
        super().__init__(f"{model}: {quota_id} (retry after {retry_after}s)")
        self.model = model
        self.quota_id = quota_id
        self.retry_after = retry_after


SHORT_WAIT_SECONDS = 90  # 이보다 짧은 retryDelay(분당 한도)는 기다렸다가 다시 시도
MAX_WAITS = 4


class AnalysisError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


def provider_model_filter(settings: Settings) -> Any:
    """공급자별 비용 합계 조건 (모델 이름 접두어). 다른 공급자의 과거 비용은 섞지 않는다."""
    if settings.mock_exam_provider == "openai":
        return MockExamAiCall.model.like("gpt-%")
    return MockExamAiCall.model.like("gemini-%")


async def monthly_spent(session: Any, settings: Settings) -> Decimal:
    value = await session.scalar(
        select(func.coalesce(func.sum(MockExamAiCall.estimated_cost_usd), 0)).where(
            MockExamAiCall.created_at >= clock.local_month_start(),
            provider_model_filter(settings),
        )
    )
    return Decimal(value or 0)


def analysis_version(settings: Settings) -> str:
    return f"{settings.mock_exam_analysis_version}.{prompts.PROMPT_VERSION}.{TAXONOMY_VERSION}"


def exam_tag(exam: PracticalExam) -> str:
    return exam.id.hex[:8]


class AiCalls:
    """외부 AI 호출 + 기록 + 예산 확인.

    자기 세션으로 바로 커밋한다 — 분석이 실패해도 비용 기록은 남는다."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        vision: VisionLlm | None,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.vision = vision
        self._last_call = 0.0

    @property
    def free_tier(self) -> bool:
        return (
            self.settings.mock_exam_provider == "gemini"
            and self.settings.mock_exam_gemini_tier == "free"
        )

    def _cost(self, model: str, input_tokens: int, output_tokens: int) -> Decimal:
        # 무료 할당량은 실제 청구가 없다 (같은 토큰의 유료 환산은 보고서에서 따로 계산)
        return Decimal(0) if self.free_tier else estimate_cost(model, input_tokens, output_tokens)

    async def _throttle(self) -> None:
        gap = self.settings.mock_exam_min_call_interval_seconds
        wait = self._last_call + gap - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        self._last_call = time.monotonic()

    async def spent(self) -> Decimal:
        """이번 달(현지) 현재 공급자 호출의 추정 비용 합계 — 서비스 전체 월 비용 상한."""
        async with self.session_factory() as s:
            return await monthly_spent(s, self.settings)

    async def _log(self, **values: Any) -> None:
        async with self.session_factory() as s:
            s.add(MockExamAiCall(id=uuid.uuid4(), **values))
            await s.commit()

    async def call(
        self,
        purpose: MockExamAiPurpose,
        *,
        model: str,
        system: str,
        prompt: str,
        images: list[bytes],
        schema: dict[str, Any],
        parse: Callable[[dict[str, Any]], Any],
        exam_id: uuid.UUID | None = None,
        accepted_work_id: uuid.UUID | None = None,
        attempt_id: uuid.UUID | None = None,
        label: str | None = None,
        retries: int = 1,
        temperature: float = 0.2,
    ) -> tuple[Any, VisionResponse]:
        """호출 → parse(응답) 검증. 형식 오류·일시 오류는 retries번 다시 시도한다 (모두 기록)."""
        if self.vision is None:
            raise AnalysisError("AI_NOT_CONFIGURED", "Gemini is not configured")
        last: Exception | None = None
        waits = 0
        attempt = 0
        while attempt <= retries:
            attempt += 1
            if await self.spent() >= Decimal(str(self.settings.mock_exam_budget_usd)):
                raise BudgetExceeded("AI budget used up")
            await self._throttle()
            ids = {
                "exam_id": exam_id,
                "accepted_work_id": accepted_work_id,
                "attempt_id": attempt_id,
            }
            started = time.monotonic()
            try:
                resp = await self.vision.generate(
                    model=model,
                    system=system,
                    prompt=prompt,
                    images=images,
                    schema=schema,
                    temperature=temperature,
                )
            except LlmError as exc:
                await self._log(
                    purpose=purpose,
                    model=model,
                    status="ERROR",
                    error_code=exc.code,
                    input_tokens=exc.input_tokens,
                    output_tokens=exc.output_tokens,
                    latency_ms=int((time.monotonic() - started) * 1000),
                    estimated_cost_usd=self._cost(model, exc.input_tokens, exc.output_tokens),
                    label=label,
                    **ids,
                )
                last = exc
                if exc.code == "LLM_RATE_LIMITED":
                    retry_after = getattr(exc, "retry_after", None)
                    if (
                        retry_after is not None
                        and retry_after <= SHORT_WAIT_SECONDS
                        and waits < MAX_WAITS
                    ):
                        waits += 1
                        attempt -= 1  # 분당 한도 대기는 재시도 횟수로 세지 않음
                        await asyncio.sleep(retry_after + 2)
                        continue
                    raise QuotaExhausted(
                        model, getattr(exc, "quota_id", None), retry_after
                    ) from None
                if exc.code == "LLM_UNAVAILABLE" and waits < MAX_WAITS:
                    waits += 1
                    attempt -= 1  # 일시적 과부하(503): 점점 길게 기다렸다가 다시
                    await asyncio.sleep(20 * waits)
                    continue
                if not exc.retryable:
                    break
                continue
            try:
                parsed = parse(resp.data)
            except prompts.InvalidModelOutput as exc:
                await self._log(
                    purpose=purpose,
                    model=model,
                    status="ERROR",
                    error_code=exc.code,
                    input_tokens=resp.input_tokens,
                    output_tokens=resp.output_tokens,
                    latency_ms=resp.latency_ms,
                    estimated_cost_usd=self._cost(model, resp.input_tokens, resp.output_tokens),
                    label=label,
                    **ids,
                )
                last = exc
                continue
            await self._log(
                purpose=purpose,
                model=model,
                status="OK",
                input_tokens=resp.input_tokens,
                output_tokens=resp.output_tokens,
                latency_ms=resp.latency_ms,
                estimated_cost_usd=self._cost(model, resp.input_tokens, resp.output_tokens),
                label=label,
                **ids,
            )
            return parsed, resp
        code = getattr(last, "code", "AI_FAILED")
        raise AnalysisError(code, str(last), retryable=bool(getattr(last, "retryable", False)))


def _taxonomy_keys(candidates: list[dict[str, str]]) -> list[str]:
    return [f.key for f in FEATURES] + [c["key"] for c in candidates]


async def exam_candidates(session: AsyncSession, exam: PracticalExam) -> list[dict[str, str]]:
    rows = (
        await session.execute(
            select(ArtFeatureTaxonomy)
            .where(ArtFeatureTaxonomy.key.startswith(f"candidate.{exam_tag(exam)}."))
            .order_by(ArtFeatureTaxonomy.key)
        )
    ).scalars()
    return [
        {
            "key": r.key,
            "label": r.label,
            "definition": r.description or "",
            "category": r.category.value,
        }
        for r in rows
    ]


class AcceptedWorkPipeline:
    """관리자용: 합격작 등록·분석·집계·경향 (CLI에서 실행)."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        store: PrivateStore,
        vision: VisionLlm | None,
        *,
        log: Callable[[str], None] = print,
    ) -> None:
        self.sf = session_factory
        self.settings = settings
        self.store = store
        self.ai = AiCalls(session_factory, settings, vision)
        self.log = log
        self.version = analysis_version(settings)

    # ------------------------------------------------------------------ 등록

    async def resolve_exam(self, s: AsyncSession, key: dict[str, Any]) -> PracticalExam:
        exam = (
            await s.execute(
                select(PracticalExam)
                .join(ExamUnit, ExamUnit.id == PracticalExam.unit_id)
                .join(University, University.id == ExamUnit.university_id)
                .where(
                    University.slug == key["university_slug"],
                    ExamUnit.name == key["unit_name"],
                    PracticalExam.admission_year == key["admission_year"],
                    PracticalExam.track == AdmissionTrack(key["track"]),
                    PracticalExam.title == key["exam_title"],
                )
            )
        ).scalar_one_or_none()
        if exam is None:
            raise AnalysisError("EXAM_NOT_FOUND", f"exam not in catalog: {key}")
        return exam

    async def register(self, manifest: dict[str, Any], base_dir: Any) -> dict[str, int]:
        """목록 파일 → accepted_works. 같은 실기고사의 같은 이미지(sha256)는 건너뛴다.
        거의 같은 이미지(dHash)는 EXCLUDED로 기록하고 이유를 남긴다. 원본 파일은 읽기만 한다."""
        from pathlib import Path

        stats = {
            "created": 0,
            "skipped_same": 0,
            "excluded_near_duplicate": 0,
            "excluded_quality": 0,
        }
        base = Path(base_dir)
        for item in manifest["accepted_works"]:
            data = (base / item["file"]).read_bytes()
            digest = imaging.sha256(data)
            async with self.sf() as s:
                exam = await self.resolve_exam(s, item["exam"])
                existing = await s.scalar(
                    select(AcceptedWork).where(
                        AcceptedWork.exam_id == exam.id, AcceptedWork.sha256 == digest
                    )
                )
                if existing is not None:
                    stats["skipped_same"] += 1
                    continue
                band = CAPTION_BAND if item.get("caption_band", True) else 0.0
                try:
                    prepared = imaging.prepare(
                        data, max_side=self.settings.mock_exam_analysis_max_side, caption_band=band
                    )
                    # 중복·일치 확인용 해시는 캡션을 자르지 않은 전체 이미지로 (학생 업로드와 같은
                    # 기준)
                    full_hash = imaging.prepare(data, max_side=800).dhash
                except imaging.ImageInvalid as exc:
                    raise AnalysisError(exc.code, f"{item['file']}: {exc}") from None
                others = (
                    (
                        await s.execute(
                            select(AcceptedWork).where(
                                AcceptedWork.exam_id == exam.id,
                                AcceptedWork.status == AcceptedWorkStatus.ACTIVE,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                dup = next(
                    (
                        o
                        for o in others
                        if o.perceptual_hash
                        and imaging.near_duplicate(o.perceptual_hash, full_hash)
                    ),
                    None,
                )
                ext = Path(item["file"]).suffix.lower() or ".png"
                original_key = f"accepted/{exam.id}/{digest}{ext}"
                analysis_key = f"accepted/{exam.id}/{digest}.analysis.jpg"
                self.store.put(original_key, data)
                self.store.put(analysis_key, prepared.jpeg())
                status, reason = AcceptedWorkStatus.ACTIVE, None
                if dup is not None:
                    status = AcceptedWorkStatus.EXCLUDED
                    reason = f"거의 같은 이미지(재업로드·크롭 추정): {dup.original_filename}"
                    stats["excluded_near_duplicate"] += 1
                elif not prepared.usable:
                    status = AcceptedWorkStatus.EXCLUDED
                    reason = f"이미지 품질: {','.join(prepared.quality['flags'])}"
                    stats["excluded_quality"] += 1
                else:
                    stats["created"] += 1
                rights = RightsStatus(item.get("rights_status", "UNCONFIRMED"))
                s.add(
                    AcceptedWork(
                        id=uuid.uuid4(),
                        exam_id=exam.id,
                        original_path=original_key,
                        analysis_path=analysis_key,
                        sha256=digest,
                        width=prepared.original_size[0],
                        height=prepared.original_size[1],
                        source=item["source"][:300],
                        usage_rights=item["usage_rights"][:300],
                        status=status,
                        data_status=CatalogDataStatus(item.get("data_status", "UNVERIFIED")),
                        quality=prepared.quality,
                        note=(item.get("note") or None),
                        source_university=item.get("source_university"),
                        source_campus=item.get("source_campus"),
                        source_caption=item.get("source_caption"),
                        original_filename=Path(item["file"]).name,
                        perceptual_hash=full_hash,
                        free_tier_allowed=bool(item.get("free_tier_allowed", False)),
                        rights_status=rights,
                        rights_checked_at=clock.utc_now()
                        if rights == RightsStatus.CONFIRMED
                        else None,
                        exclusion_reason=reason,
                    )
                )
                await s.commit()
        return stats

    # ------------------------------------------------------------------ 분석

    async def _works(self, s: AsyncSession, exam_id: uuid.UUID) -> list[AcceptedWork]:
        return list(
            (
                await s.execute(
                    select(AcceptedWork)
                    .where(
                        AcceptedWork.exam_id == exam_id,
                        AcceptedWork.status == AcceptedWorkStatus.ACTIVE,
                        AcceptedWork.rights_status == RightsStatus.CONFIRMED,
                        # 무료 등급: 입력이 Google 제품 개선에 쓰일 수 있음 → 운영자가 허용한 작품만
                        AcceptedWork.free_tier_allowed
                        if self.settings.mock_exam_provider == "gemini"
                        and self.settings.mock_exam_gemini_tier == "free"
                        else true(),
                    )
                    .order_by(AcceptedWork.original_filename, AcceptedWork.created_at)
                )
            ).scalars()
        )

    async def metrics_for(self, s: AsyncSession, work: AcceptedWork) -> AcceptedWorkMetrics:
        row = await s.scalar(
            select(AcceptedWorkMetrics).where(
                AcceptedWorkMetrics.accepted_work_id == work.id,
                AcceptedWorkMetrics.metrics_version == metrics.METRICS_VERSION,
            )
        )
        if row is not None:
            return row
        data = self.store.get(work.analysis_path or work.original_path)
        rgb = imaging.load_rgb(data)[0]
        values, reliability = metrics.extract(rgb, work.quality or {})
        del rgb
        row = AcceptedWorkMetrics(
            id=uuid.uuid4(),
            accepted_work_id=work.id,
            metrics_version=metrics.METRICS_VERSION,
            status=AnalysisRunStatus.SUCCEEDED,
            metrics=values,
            reliability=reliability,
            extracted_at=clock.utc_now(),
        )
        s.add(row)
        await s.flush()
        return row

    async def run_metrics(self, exam_id: uuid.UUID) -> int:
        n = 0
        async with self.sf() as s:
            works = await self._works(s, exam_id)
        for w in works:
            async with self.sf() as s:
                work = await s.get(AcceptedWork, w.id)
                assert work is not None
                await self.metrics_for(s, work)
                await s.commit()
                n += 1
        return n

    async def discover(self, exam_id: uuid.UUID, model: str) -> list[dict[str, str]]:
        """여러 합격작을 함께 보고 표준 목록에 없는 공통 후보를 찾는다.

        실기고사당 1회, 결과는 분류표(candidate.*)에 저장해 다시 호출하지 않는다."""
        async with self.sf() as s:
            exam = await s.get(PracticalExam, exam_id)
            assert exam is not None
            existing = await exam_candidates(s, exam)
            # 탐색을 이미 했으면 (남긴 후보가 0개여도) 다시 호출하지 않는다 — 후보가 바뀌면 작품별
            # 분석
            # 캐시(특징 키 목록)가 맞지 않아 전체 재분석이 일어나기 때문
            done = await s.scalar(
                select(ArtFeatureTaxonomy.id).where(
                    ArtFeatureTaxonomy.key == f"discovery.{exam_tag(exam)}"
                )
            )
            if existing or done:
                return existing
            works = await self._works(s, exam_id)
        images = []
        for w in works:
            rgb = imaging.load_rgb(self.store.get(w.analysis_path or w.original_path))[0]
            small = imaging.resize_max(rgb, 768)
            images.append(imaging.Prepared(small, "", "", (0, 0)).jpeg(85))
        tag = exam_tag(exam)
        candidates, _ = await self.ai.call(
            MockExamAiPurpose.EXAM_DISCOVERY,
            model=model,
            system=prompts.SAFETY,
            prompt=prompts.discovery_prompt(len(images)),
            images=images,
            schema=prompts.DISCOVERY_SCHEMA,
            parse=lambda d: prompts.parse_candidates(d, tag),
            exam_id=exam_id,
        )
        kept = [c for c in candidates if not c["subject_specific"]]
        async with self.sf() as s:
            s.add(
                ArtFeatureTaxonomy(
                    id=uuid.uuid4(),
                    key=f"discovery.{tag}",
                    category=ArtFeatureCategory.OTHER,
                    label="공통 후보 탐색 완료 표시",
                    description=f"kept={len(kept)} dropped={len(candidates) - len(kept)}",
                    synonyms=[],
                )
            )
            for c in kept:
                s.add(
                    ArtFeatureTaxonomy(
                        id=uuid.uuid4(),
                        key=c["key"],
                        category=ArtFeatureCategory(c["category"]),
                        label=c["label"],
                        description=c["definition"],
                        synonyms=[],
                    )
                )
            await s.commit()
        dropped = [c["label"] for c in candidates if c["subject_specific"]]
        if dropped:
            self.log(f"  출제 소재 관련 후보 제외: {dropped}")
        return kept

    async def analyze_work(
        self,
        work_id: uuid.UUID,
        model: str,
        candidates: list[dict[str, str]],
        *,
        use_metrics: bool | None = None,
        force: bool = False,
        label: str | None = None,
        persist: bool = True,
    ) -> dict[str, Any]:
        """합격작 1장 특징 분석. 같은 버전·모델 결과가 있으면 호출하지 않고 그 결과를 돌려준다."""
        keys = _taxonomy_keys(candidates)
        async with self.sf() as s:
            work = await s.get(AcceptedWork, work_id)
            assert work is not None
            if persist and not force:
                rows = (
                    (
                        await s.execute(
                            select(AcceptedWorkFeature).where(
                                AcceptedWorkFeature.accepted_work_id == work.id,
                                AcceptedWorkFeature.analysis_version == self.version,
                                AcceptedWorkFeature.model == model,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                if rows and {r.feature_key for r in rows} >= set(keys):
                    return {"cached": True}
            m = await self.metrics_for(s, work)
            await s.commit()
            if use_metrics is None:
                use_metrics = self.settings.mock_exam_prompt_metrics
            key_values = metrics.key_values(m.metrics) if use_metrics and m.metrics else None
            image = self.store.get(work.analysis_path or work.original_path)
            exam_id = work.exam_id
        try:
            parsed, resp = await self.ai.call(
                MockExamAiPurpose.ACCEPTED_FEATURES
                if persist
                else MockExamAiPurpose.MODEL_COMPARISON,
                model=model,
                system=prompts.SAFETY,
                prompt=prompts.feature_prompt(candidates, key_values),
                images=[image],
                schema=prompts.FEATURE_SCHEMA,
                parse=lambda d: prompts.parse_features(d, keys),
                exam_id=exam_id,
                accepted_work_id=work_id,
                label=label,
            )
        except AnalysisError as exc:
            if persist:
                async with self.sf() as s:
                    work = await s.get(AcceptedWork, work_id)
                    assert work is not None
                    work.analysis_status = AnalysisRunStatus.FAILED
                    work.analysis_error = f"{exc.code}"[:300]
                    await s.commit()
            raise
        if not persist:
            return {"parsed": parsed, "response": resp}
        now = clock.utc_now()
        async with self.sf() as s:
            await s.execute(
                delete(AcceptedWorkFeature).where(
                    AcceptedWorkFeature.accepted_work_id == work_id,
                    AcceptedWorkFeature.analysis_version == self.version,
                    AcceptedWorkFeature.model == model,
                )
            )
            cats = {c["key"]: c["category"] for c in candidates}
            for key in keys:
                f = parsed["features"][key]
                s.add(
                    AcceptedWorkFeature(
                        id=uuid.uuid4(),
                        accepted_work_id=work_id,
                        feature_key=key,
                        category=BY_KEY[key].category
                        if key in BY_KEY
                        else ArtFeatureCategory(cats[key]),
                        observation=FeatureObservation(f["observation"]),
                        observed_text=(f["evidence"] or "-")[:1000],
                        evidence=f["evidence"][:1000] or None,
                        region=f["region"][:200] or None,
                        related_metrics=(
                            {
                                k: key_values[k]
                                for k in BY_KEY[key].related_metrics
                                if k in key_values
                            }
                            if key in BY_KEY and key_values
                            else None
                        ),
                        model=model,
                        analysis_version=self.version,
                        analyzed_at=now,
                    )
                )
            # 새 특징(목록 밖) 메모는 OTHER 범주로 기록만 (집계에는 공통 후보 탐색 결과만 쓴다)
            for i, n in enumerate(parsed["new_features"], start=1):
                s.add(
                    AcceptedWorkFeature(
                        id=uuid.uuid4(),
                        accepted_work_id=work_id,
                        feature_key=f"note.{i}",
                        category=ArtFeatureCategory.OTHER,
                        observation=FeatureObservation.OBSERVED,
                        observed_text=f"{n['name']}: {n['definition']}"[:1000],
                        evidence=n["evidence"] or None,
                        region=n["region"] or None,
                        related_metrics={"subject_specific": n["subject_specific"]},
                        model=model,
                        analysis_version=self.version,
                        analyzed_at=now,
                    )
                )
            work = await s.get(AcceptedWork, work_id)
            assert work is not None
            work.analysis_status = AnalysisRunStatus.SUCCEEDED
            work.analysis_version = self.version
            work.analysis_error = None
            await s.commit()
        return {"cached": False, "latency_ms": resp.latency_ms, "cost": resp.cost}

    async def analyze_exam(
        self, exam_id: uuid.UUID, model: str, *, retry_failed: bool = True, limit: int | None = None
    ) -> dict[str, int]:
        async with self.sf() as s:
            exam = await s.get(PracticalExam, exam_id)
            assert exam is not None
            works = await self._works(s, exam_id)
            candidates = await exam_candidates(s, exam)
        stats = {"analyzed": 0, "cached": 0, "failed": 0}
        gate = asyncio.Semaphore(self.settings.mock_exam_concurrency)

        async def one(w: AcceptedWork) -> None:
            async with gate:
                try:
                    r = await self.analyze_work(w.id, model, candidates)
                except AnalysisError as exc:
                    stats["failed"] += 1
                    self.log(f"  실패 {w.original_filename}: {exc.code}")
                    return
                stats["cached" if r.get("cached") else "analyzed"] += 1
                self.log(f"  {w.original_filename}: {'캐시' if r.get('cached') else 'OK'}")

        todo = [
            w
            for w in works[:limit]
            if not (w.analysis_status == AnalysisRunStatus.FAILED and not retry_failed)
        ]
        # 동시 실행 (QuotaExhausted·BudgetExceeded는 그대로 올라가 전체를 멈춘다)
        await asyncio.gather(*(one(w) for w in todo))
        return stats

    # ------------------------------------------------------------------ 집계

    async def work_analyses(
        self, s: AsyncSession, exam_ids: list[uuid.UUID], model: str, keys: list[str]
    ) -> list[aggregate.WorkAnalysis]:
        works = (
            (
                await s.execute(
                    select(AcceptedWork).where(
                        AcceptedWork.exam_id.in_(exam_ids),
                        AcceptedWork.status == AcceptedWorkStatus.ACTIVE,
                        AcceptedWork.rights_status == RightsStatus.CONFIRMED,
                        AcceptedWork.analysis_status == AnalysisRunStatus.SUCCEEDED,
                    )
                )
            )
            .scalars()
            .all()
        )
        out = []
        for w in works:
            rows = (
                (
                    await s.execute(
                        select(AcceptedWorkFeature).where(
                            AcceptedWorkFeature.accepted_work_id == w.id,
                            AcceptedWorkFeature.analysis_version == self.version,
                            AcceptedWorkFeature.model == model,
                            AcceptedWorkFeature.feature_key.in_(keys),
                        )
                    )
                )
                .scalars()
                .all()
            )
            if not rows:
                continue
            m = await self.metrics_for(s, w)
            out.append(
                aggregate.WorkAnalysis(
                    work_id=str(w.id),
                    features={
                        r.feature_key: {
                            "observation": r.observation.value,
                            "evidence": r.evidence or "",
                            "region": r.region or "",
                        }
                        for r in rows
                    },
                    key_values=metrics.key_values(m.metrics) if m.metrics else {},
                    reliability={
                        k: v for k, v in (m.reliability or {}).items() if isinstance(v, str)
                    },
                )
            )
        return out

    async def aggregate_exam(self, exam_id: uuid.UUID, model: str) -> list[aggregate.CommonFeature]:
        async with self.sf() as s:
            exam = await s.get(PracticalExam, exam_id)
            assert exam is not None
            candidates = await exam_candidates(s, exam)
            keys = _taxonomy_keys(candidates)
            works = await self.work_analyses(s, [exam_id], model, keys)
            if not works:
                raise AnalysisError("NO_ANALYZED_WORKS", "no analyzed accepted works")
            features = aggregate.exam_common(
                works,
                keys,
                min_ratio=self.settings.mock_exam_common_min_ratio,
                min_works=self.settings.mock_exam_common_min_works,
            )
            dists = aggregate.metric_distributions(works)
            await s.execute(
                delete(ExamCommonFeature).where(
                    ExamCommonFeature.exam_id == exam_id,
                    ExamCommonFeature.analysis_version == self.version,
                )
            )
            now = clock.utc_now()
            labels = {c["key"]: c for c in candidates}
            for f in features:
                feature = BY_KEY.get(f.key)
                s.add(
                    ExamCommonFeature(
                        id=uuid.uuid4(),
                        exam_id=exam_id,
                        feature_key=f.key,
                        category=feature.category
                        if feature
                        else ArtFeatureCategory(labels[f.key]["category"]),
                        description=(
                            feature.definition if feature else labels[f.key]["definition"]
                        )[:1000],
                        observed_work_ids=[uuid.UUID(i) for i in f.observed_ids],
                        frequency=f.observed,
                        sample_size=f.valid,
                        metric_distribution={
                            k: dists[k]
                            for k in (feature.related_metrics if feature else ())
                            if dists.get(k)
                        }
                        or None,
                        evidence={
                            "label": feature.label if feature else labels[f.key]["label"],
                            "ratio": f.ratio,
                            "uncertain": f.uncertain,
                            "common": f.common,
                            "examples": f.evidence,
                            "min_ratio": self.settings.mock_exam_common_min_ratio,
                            "min_works": self.settings.mock_exam_common_min_works,
                        },
                        confidence=Decimal(str(round((f.valid - f.uncertain) / f.valid, 3)))
                        if f.valid
                        else None,
                        model=model,
                        analysis_version=self.version,
                        computed_at=now,
                    )
                )
            s.add(
                ExamCommonFeature(
                    id=uuid.uuid4(),
                    exam_id=exam_id,
                    feature_key=EXAM_METRICS_KEY,
                    category=ArtFeatureCategory.OTHER,
                    description="실기고사 합격작 전체의 대표 정량 지표 분포 (내부 전용)",
                    observed_work_ids=[uuid.UUID(w.work_id) for w in works],
                    frequency=len(works),
                    sample_size=len(works),
                    metric_distribution=dists,
                    evidence={"common": False, "ratio": 0},
                    model=model,
                    analysis_version=self.version,
                    computed_at=now,
                )
            )
            await s.commit()
        return features

    # ------------------------------------------------------------------ 경향

    async def build_trend(
        self,
        university_slug: str,
        unit_name: str,
        model: str,
        trend_model: str,
        *,
        basis: str,
        publish: bool,
    ) -> dict[str, Any]:
        """실기 단위의 학년도별 공통 특징 → 두 학년도 공통 → 경향 통계 저장 → 경향 문구 생성·검증.
        같은 학년도의 수시·정시는 합쳐서 본다 (개별 실기고사 비교에서는 계속 나눈다)."""
        async with self.sf() as s:
            row = (
                await s.execute(
                    select(ExamUnit, University)
                    .join(University, University.id == ExamUnit.university_id)
                    .where(University.slug == university_slug, ExamUnit.name == unit_name)
                )
            ).one()
            unit, uni = row
            exams = (
                (
                    await s.execute(
                        select(PracticalExam).where(
                            PracticalExam.unit_id == unit.id, PracticalExam.is_active
                        )
                    )
                )
                .scalars()
                .all()
            )
            per_year: dict[int, list[aggregate.CommonFeature]] = {}
            metrics_by_year: dict[int, Any] = {}
            sizes: dict[int, int] = {}
            tracks = sorted({e.track.value for e in exams})
            for year in sorted({e.admission_year for e in exams}):
                ids = [e.id for e in exams if e.admission_year == year]
                keys = [
                    f.key for f in FEATURES
                ]  # 학년도 간 비교는 표준 목록만 (후보는 해마다 다름)
                works = await self.work_analyses(s, ids, model, keys)
                if not works:
                    continue
                sizes[year] = len(works)
                per_year[year] = aggregate.exam_common(
                    works,
                    keys,
                    min_ratio=self.settings.mock_exam_common_min_ratio,
                    min_works=self.settings.mock_exam_common_min_works,
                )
                metrics_by_year[year] = aggregate.metric_distributions(works)
        if len(per_year) < 2:
            raise AnalysisError("TREND_NEEDS_TWO_YEARS", "need analyzed works from two years")
        cross = aggregate.cross_year(
            per_year, trend_min_ratio=self.settings.mock_exam_trend_min_ratio
        )
        stats = {
            "tracks": tracks,
            "sample_size_by_year": {str(y): n for y, n in sizes.items()},
            "both": cross["both"],
            "year_only": cross["year_only"],
            "by_year": {
                str(y): [
                    {
                        "key": f.key,
                        "ratio": f.ratio,
                        "observed": f.observed,
                        "valid": f.valid,
                        "common": f.common,
                    }
                    for f in rows
                ]
                for y, rows in per_year.items()
            },
            "metric_trend": aggregate.metric_trend(metrics_by_year),
            "thresholds": {
                "common_min_ratio": self.settings.mock_exam_common_min_ratio,
                "common_min_works": self.settings.mock_exam_common_min_works,
                "trend_min_ratio": self.settings.mock_exam_trend_min_ratio,
            },
            "basis": basis,
            "model": model,
        }
        both = [
            {
                "key": e["key"],
                "label": BY_KEY[e["key"]].label,
                "definition": BY_KEY[e["key"]].definition,
            }
            for e in cross["both"]
        ][:8]
        if not both:
            raise AnalysisError("TREND_NO_COMMON", "no feature common to both years")
        allowed = {f["key"] for f in both}
        summary, _ = await self.ai.call(
            MockExamAiPurpose.TREND_SUMMARY,
            model=trend_model,
            system=prompts.SAFETY,
            prompt=prompts.trend_prompt(basis, both),
            images=[],
            schema=prompts.TREND_SCHEMA,
            parse=lambda d: prompts.validate_trend(d, allowed),
            retries=2,
        )
        stats["summary_used_keys"] = summary["used_feature_keys"]
        now = clock.utc_now()
        async with self.sf() as s:
            analysis = TrendAnalysis(
                id=uuid.uuid4(),
                university_id=uni.id,
                unit_id=unit.id,
                department_id=None,
                years=sorted(per_year),
                stats=stats,
                sample_size=sum(sizes.values()),
                analysis_version=self.version,
                computed_at=now,
            )
            s.add(analysis)
            await s.flush()
            status = PublicationStatus.PUBLISHED if publish else PublicationStatus.DRAFT
            for unit_id in (unit.id, None):  # 단위(학과 선택 화면)와 대학(대학 선택 화면) 둘 다
                old = (
                    (
                        await s.execute(
                            select(TrendSummary).where(
                                TrendSummary.university_id == uni.id,
                                TrendSummary.unit_id.is_(None)
                                if unit_id is None
                                else TrendSummary.unit_id == unit_id,
                                TrendSummary.department_id.is_(None),
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                for o in old:
                    o.status = PublicationStatus.HIDDEN
                s.add(
                    TrendSummary(
                        id=uuid.uuid4(),
                        university_id=uni.id,
                        unit_id=unit_id,
                        analysis_id=analysis.id,
                        tags=summary["tags"],
                        summary=summary["summary"],
                        data_status=CatalogDataStatus.UNVERIFIED,
                        basis_note=basis[:200],
                        status=status,
                        published_at=now if publish else None,
                    )
                )
            await s.commit()
        return {"stats": stats, "summary": summary}


# ============================================================================ 학생 비교


async def exam_reference(
    s: AsyncSession, exam_id: uuid.UUID, version: str
) -> tuple[list[dict[str, Any]], dict[str, Any], str | None]:
    """같은 실기고사 합격작 공통 특징 (현재 분석 버전). (특징 목록, 지표 분포, 모델)."""
    rows = (
        (
            await s.execute(
                select(ExamCommonFeature).where(
                    ExamCommonFeature.exam_id == exam_id,
                    ExamCommonFeature.analysis_version == version,
                )
            )
        )
        .scalars()
        .all()
    )
    feats, dists, model = [], {}, None
    for r in rows:
        if r.feature_key == EXAM_METRICS_KEY:
            dists = r.metric_distribution or {}
            continue
        ev = r.evidence or {}
        model = r.model
        feats.append(
            {
                "key": r.feature_key,
                "label": ev.get("label", r.feature_key),
                "definition": r.description or "",
                "ratio": float(ev.get("ratio", 0)),
                "common": bool(ev.get("common")),
                "examples": list(ev.get("examples") or [])[:3],
            }
        )
    return feats, dists, model


async def reference_ready(s: AsyncSession, exam_id: uuid.UUID, version: str) -> bool:
    n = await s.scalar(
        select(func.count())
        .select_from(ExamCommonFeature)
        .where(
            ExamCommonFeature.exam_id == exam_id,
            ExamCommonFeature.analysis_version == version,
            ExamCommonFeature.feature_key == EXAM_METRICS_KEY,
        )
    )
    return bool(n)


async def analyze_student_image(
    ai: AiCalls,
    settings: Settings,
    image: bytes,
    exam_id: uuid.UUID,
    feats: list[dict[str, Any]],
    dists: dict[str, Any],
    candidates: list[dict[str, str]],
    *,
    attempt_id: uuid.UUID | None = None,
    label: str | None = None,
) -> dict[str, Any]:
    """학생 작품 이미지 1장 → 전처리·OpenCV → Gemini 특징 → 비교 → 글 피드백 (저장은 호출한 쪽).

    실제 학생 분석(Worker)과 홀드아웃 검증(CLI)이 같은 함수를 쓴다.
    """
    t0 = time.monotonic()
    prepared = imaging.prepare(image, max_side=settings.mock_exam_analysis_max_side)
    if not prepared.usable:
        raise AnalysisError("IMAGE_QUALITY", "The photo is too blurry or badly exposed")
    values, reliability = metrics.extract(prepared.rgb, prepared.quality)
    key_values = metrics.key_values(values)
    jpeg = prepared.jpeg()
    del prepared
    keys = _taxonomy_keys(candidates)
    student_model = settings.mock_exam_model("student")
    t1 = time.monotonic()
    parsed, resp1 = await ai.call(
        MockExamAiPurpose.STUDENT_FEATURES,
        model=student_model,
        system=prompts.SAFETY,
        prompt=prompts.feature_prompt(
            candidates, key_values if settings.mock_exam_prompt_metrics else None
        ),
        images=[jpeg],
        schema=prompts.FEATURE_SCHEMA,
        parse=lambda d: prompts.parse_features(d, keys),
        attempt_id=attempt_id,
        label=label,
        exam_id=exam_id,
    )
    rel = {k: v for k, v in reliability.items() if isinstance(v, str)}
    comparison = aggregate.compare_student(parsed["features"], key_values, rel, feats, dists)
    labels = {f["key"]: f for f in feats}
    context = {
        "exam_common_features": [
            {
                "key": f["key"],
                "label": f["label"],
                "definition": f["definition"],
                "examples": f["examples"],
            }
            for f in feats
            if f["common"]
        ],
        "comparison": {
            "shared": [
                {
                    "key": k,
                    "label": labels[k]["label"],
                    "student_evidence": parsed["features"][k]["evidence"],
                    "region": parsed["features"][k]["region"],
                }
                for k in comparison["shared"]
            ],
            "missing": [
                {
                    "key": k,
                    "label": labels[k]["label"],
                    "student_evidence": parsed["features"][k]["evidence"],
                }
                for k in comparison["missing"]
            ],
            "unclear": [{"key": k, "label": labels[k]["label"]} for k in comparison["unclear"]],
            "student_distinctive": [
                {
                    "key": k,
                    "label": prompts.label(k, {c["key"]: c for c in candidates}),
                    "student_evidence": parsed["features"][k]["evidence"],
                }
                for k in comparison["student_distinctive"]
            ],
            "tendencies_vs_accepted": {
                v["label"]: {
                    "LOWER": "합격작보다 낮은 편",
                    "HIGHER": "합격작보다 높은 편",
                    "WITHIN": "합격작과 비슷한 범위",
                }[v["position"]]
                for v in comparison["metric_positions"].values()
            },
        },
        "student_subject_matter": parsed["subject_matter"],
    }
    allowed = set(keys)
    # v1.7 단계별 요약: 항목마다 근거로 쓸 수 있는 특징 키 (실제 비교 결과에 있는 것만)
    groups = {
        "traits": {f["key"] for f in feats if f["common"]},
        "shared": set(comparison["shared"]),
        "improve": set(comparison["missing"]) | set(comparison["unclear"]),
        "keep": set(comparison["student_distinctive"]) | set(comparison["shared"]),
    }
    t2 = time.monotonic()
    feedback, resp2 = await ai.call(
        MockExamAiPurpose.STUDENT_FEEDBACK,
        model=settings.mock_exam_model("feedback"),
        system=prompts.SAFETY,
        prompt=prompts.feedback_prompt(context),
        images=[jpeg],
        schema=prompts.FEEDBACK_SCHEMA,
        parse=lambda d: prompts.validate_feedback(d, allowed, groups),
        attempt_id=attempt_id,
        label=label,
        exam_id=exam_id,
        retries=2,
        temperature=0.4,
    )
    return {
        "values": values,
        "reliability": reliability,
        "parsed": parsed,
        "comparison": comparison,
        "feedback": feedback,
        "latency_ms": resp1.latency_ms + resp2.latency_ms,
        "student_model": student_model,
        # v1.6.2 단계별 소요 시간 (ms): 전처리·OpenCV / 특징 단계 전체(검사·기록 포함)
        # ·그중 모델 응답 / 글 단계 전체·그중 모델 응답
        "timings": {
            "preprocess_ms": int((t1 - t0) * 1000),
            "features_ms": int((t2 - t1) * 1000),
            "features_api_ms": resp1.latency_ms,
            "feedback_ms": int((time.monotonic() - t2) * 1000),
            "feedback_api_ms": resp2.latency_ms,
        },
    }


class StudentAnalysis:
    """학생 최종 완성작 1장 분석 → 비교 → 글 피드백 (Worker에서 실행)."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        vision: VisionLlm | None,
    ) -> None:
        self.sf = session_factory
        self.settings = settings
        self.ai = AiCalls(session_factory, settings, vision)
        self.version = analysis_version(settings)

    async def run(self, attempt_id: uuid.UUID, photo_id: uuid.UUID, image: bytes) -> uuid.UUID:
        """반환: 공개된 피드백 ID. 실패하면 AnalysisError (내부 분석 행에 오류 기록)."""
        async with self.sf() as s:
            attempt = await s.get(MockExamAttempt, attempt_id)
            if attempt is None or attempt.final_photo_id != photo_id:
                raise AnalysisError("PHOTO_CHANGED", "The final photo changed")
            exam = await s.get(PracticalExam, attempt.exam_id)
            assert exam is not None
            feats, dists, _ref_model = await exam_reference(s, exam.id, self.version)
            if not feats:
                raise AnalysisError("NO_REFERENCE", "This exam has no accepted-work analysis")
            candidates = await exam_candidates(s, exam)
            row = MockExamInternalAnalysis(
                id=uuid.uuid4(),
                attempt_id=attempt_id,
                photo_id=photo_id,
                status=AnalysisRunStatus.PENDING,
                analysis_version=self.version,
                photo_sha256=imaging.sha256(image),
            )
            s.add(row)
            await s.commit()
            analysis_id = row.id
        if (
            self.settings.mock_exam_provider == "gemini"
            and self.settings.mock_exam_gemini_tier == "free"
        ) and not await self._permitted_demo_image(image):
            # 무료 등급에서는 실제 학생(대부분 미성년자) 작품을 보내지 않는다. 사용 허용된 합격작
            # 이미지
            # (시연용 업로드)만 통과 — 내용(지각 해시)으로 판정하므로 다른 사진은 보낼 수 없다
            async with self.sf() as s:
                row = await s.get(MockExamInternalAnalysis, analysis_id)
                assert row is not None
                row.status = AnalysisRunStatus.FAILED
                row.error_code = "FREE_TIER_STUDENT_BLOCKED"
                await s.commit()
            raise AnalysisError("FREE_TIER_STUDENT_BLOCKED", "Free tier: student work is not sent")
        try:
            return await self._run(
                analysis_id, attempt_id, photo_id, exam, image, feats, dists, candidates
            )
        except (AnalysisError, BudgetExceeded, QuotaExhausted, imaging.ImageInvalid) as exc:
            code = (
                "AI_QUOTA_EXHAUSTED"
                if isinstance(exc, QuotaExhausted)
                else getattr(exc, "code", "AI_BUDGET_EXCEEDED")
            )
            async with self.sf() as s:
                row = await s.get(MockExamInternalAnalysis, analysis_id)
                assert row is not None
                row.status = AnalysisRunStatus.FAILED
                row.error_code = code[:50]
                await s.commit()
            if isinstance(exc, BudgetExceeded):
                raise AnalysisError("AI_BUDGET_EXCEEDED", "The AI budget is used up") from None
            if isinstance(exc, QuotaExhausted):
                raise AnalysisError("AI_QUOTA_EXHAUSTED", "Free AI quota is used up") from None
            if isinstance(exc, imaging.ImageInvalid):
                raise AnalysisError(exc.code, str(exc)) from None
            raise

    async def _permitted_demo_image(self, image: bytes) -> bool:
        try:
            dh = imaging.prepare(image, max_side=800).dhash
        except imaging.ImageInvalid:
            return False
        async with self.sf() as s:
            hashes = (
                (
                    await s.execute(
                        select(AcceptedWork.perceptual_hash).where(
                            AcceptedWork.free_tier_allowed,
                            AcceptedWork.rights_status == RightsStatus.CONFIRMED,
                            AcceptedWork.perceptual_hash.isnot(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
        return any(imaging.near_duplicate(h, dh, threshold=8) for h in hashes)

    async def _run(
        self,
        analysis_id: uuid.UUID,
        attempt_id: uuid.UUID,
        photo_id: uuid.UUID,
        exam: PracticalExam,
        image: bytes,
        feats: list[dict[str, Any]],
        dists: dict[str, Any],
        candidates: list[dict[str, str]],
    ) -> uuid.UUID:
        r = await analyze_student_image(
            self.ai,
            self.settings,
            image,
            exam.id,
            feats,
            dists,
            candidates,
            attempt_id=attempt_id,
        )
        values, reliability, parsed = r["values"], r["reliability"], r["parsed"]
        comparison, feedback, student_model = r["comparison"], r["feedback"], r["student_model"]
        store_started = time.monotonic()
        now = clock.utc_now()
        async with self.sf() as s:
            row = await s.get(MockExamInternalAnalysis, analysis_id)
            assert row is not None
            row.status = AnalysisRunStatus.SUCCEEDED
            row.metrics = values
            row.reliability = reliability
            row.features = {
                "features": parsed["features"],
                "new_features": parsed["new_features"],
                "subject_matter": parsed["subject_matter"],
            }
            row.comparison = comparison | {"latency_ms": r["latency_ms"]}
            if feedback.get("sections"):
                # v1.7 화면용 단계별 요약 (검증 통과분). 없으면 화면은 기존 글 방식
                row.comparison = row.comparison | {FEEDBACK_SECTIONS_KEY: feedback["sections"]}
            row.model = student_model
            row.analyzed_at = now
            # 같은 응시의 이전 공개 피드백은 숨긴다 (최신 사진 기준 1개)
            for old in (
                await s.execute(
                    select(MockExamFeedback).where(
                        MockExamFeedback.attempt_id == attempt_id,
                        MockExamFeedback.status == PublicationStatus.PUBLISHED,
                    )
                )
            ).scalars():
                old.status = PublicationStatus.HIDDEN
            fb = MockExamFeedback(
                id=uuid.uuid4(),
                attempt_id=attempt_id,
                analysis_id=analysis_id,
                common_traits=feedback["common_traits"],
                similarities=feedback["similarities"],
                differences=feedback["differences"],
                suggestions=feedback["suggestions"],
                # 자동 검증(숫자·평가어 금지·근거 키 확인)을 통과한 글만 공개
                status=PublicationStatus.PUBLISHED,
                published_at=now,
                photo_id=photo_id,
                improvement_keys=feedback["different_keys"][:20],
                model=self.settings.mock_exam_model("feedback"),
            )
            s.add(fb)
            await s.commit()
        logger.info(
            "mock exam analysis timings",
            extra={
                "attempt_id": str(attempt_id),
                **r.get("timings", {}),
                "store_ms": int((time.monotonic() - store_started) * 1000),
            },
        )
        return fb.id

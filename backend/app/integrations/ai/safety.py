"""v1.6.1 청소년 안전장치 (OpenAI Under-18 API guidance).

출처: developers.openai.com/api/docs/guides/safety-checks/under-18-api-guidance (Safety standards)
- "age-appropriate content filters" → 모든 AI 글 출력과 입력 이미지를 OpenAI Moderation(무료)으로
  검사, 걸리면 학생에게 보여 주지 않는다 (`AI_CONTENT_FLAGGED`).
- "monitoring and reporting mechanisms, including escalation paths for high-risk interactions"
  → 입력 글(첨삭 전사문 등)에서 자해 위험이 감지되면 처리를 멈추고(`AI_SELF_HARM_RISK`)
  자동 안전 신고를 남겨 운영자 검토 목록에 올린다 (runner). 학생 화면에는 상담 전화 안내.
- 남용 감지용 `safety_identifier`: 사용자 ID 해시만 보낸다 (이름·이메일 아님).

Moderation 호출이 실패하면 결과를 보여 주지 않는다 (fail closed, 재시도 가능 오류).
"""

from __future__ import annotations

import base64
import json
import logging
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import Settings
from app.integrations.ai.gemini import LlmError

logger = logging.getLogger(__name__)

MODERATION_MODEL = "omni-moderation-latest"

# 지금 처리 중인 작업의 사용자 (Worker가 작업마다 설정) → safety_identifier
current_user_key: ContextVar[str | None] = ContextVar("artmate_ai_user_key", default=None)

SELF_HARM = ("self-harm", "self-harm/intent", "self-harm/instructions")
# 미술 작품 이미지: 폭력·무기 묘사는 표현 주제일 수 있어 막지 않는다 (성적·자해 관련만 차단)
IMAGE_BLOCK = ("sexual", "sexual/minors", *SELF_HARM)

AI_CONTENT_FLAGGED = "AI_CONTENT_FLAGGED"
AI_SELF_HARM_RISK = "AI_SELF_HARM_RISK"
SAFETY_CODES = (AI_CONTENT_FLAGGED, AI_SELF_HARM_RISK)


def safety_identifier(user_id: str) -> str:
    from app.integrations.ai.openai_image import safety_identifier as _sid

    return _sid(user_id)


def current_safety_identifier() -> str | None:
    key = current_user_key.get()
    return safety_identifier(key) if key else None


@dataclass(frozen=True, slots=True)
class ModerationResult:
    flagged: bool
    categories: tuple[str, ...]


class Moderator:
    def __init__(
        self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        assert settings.openai_api_key is not None
        self._key = settings.openai_api_key.get_secret_value()
        self._url = f"{str(settings.openai_api_base).rstrip('/')}/moderations"
        self._transport = transport

    async def check(
        self,
        *,
        texts: list[str] = (),
        images: list[bytes] = (),  # type: ignore[assignment]
    ) -> ModerationResult:
        parts: list[dict[str, Any]] = [{"type": "text", "text": t[:30000]} for t in texts if t]
        parts += [
            {
                "type": "image_url",
                "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(i).decode()},
            }
            for i in images
        ]
        if not parts:
            return ModerationResult(False, ())
        try:
            async with httpx.AsyncClient(timeout=30, transport=self._transport) as c:
                r = await c.post(
                    self._url,
                    json={"model": MODERATION_MODEL, "input": parts},
                    headers={"Authorization": f"Bearer {self._key}"},
                )
        except httpx.HTTPError:
            raise LlmError(
                "MODERATION_UNAVAILABLE", "Moderation request failed", retryable=True
            ) from None
        if r.status_code >= 400:
            logger.warning("moderation error", extra={"status": r.status_code})
            raise LlmError(
                "MODERATION_UNAVAILABLE", f"Moderation responded {r.status_code}", retryable=True
            )
        flagged = False
        cats: set[str] = set()
        for res in r.json().get("results") or []:
            flagged = flagged or bool(res.get("flagged"))
            cats |= {k for k, v in (res.get("categories") or {}).items() if v}
        return ModerationResult(flagged, tuple(sorted(cats)))


def _blocked(code: str, cats: tuple[str, ...], in_tok: int = 0, out_tok: int = 0) -> LlmError:
    err = LlmError(code, "categories=" + ",".join(cats), retryable=False)
    err.input_tokens, err.output_tokens = in_tok, out_tok
    logger.warning("ai content blocked", extra={"code": code, "categories": list(cats)})
    return err


class ModeratedLlm:
    """요약·성장 LLM 래퍼: 입력 자해 위험 → 중단·신고, 출력 부적절 → 숨김."""

    def __init__(self, inner: Any, moderator: Moderator) -> None:
        self.inner = inner
        self.moderator = moderator

    @property
    def model_name(self) -> str:
        return str(self.inner.model_name)

    async def generate(self, *, system: str, prompt: str, schema: dict[str, Any]) -> Any:
        before = await self.moderator.check(texts=[prompt])
        if any(c in SELF_HARM for c in before.categories):
            raise _blocked(AI_SELF_HARM_RISK, before.categories)
        response = await self.inner.generate(system=system, prompt=prompt, schema=schema)
        after = await self.moderator.check(texts=[response.text])
        if after.flagged:
            code = (
                AI_SELF_HARM_RISK
                if any(c in SELF_HARM for c in after.categories)
                else AI_CONTENT_FLAGGED
            )
            raise _blocked(code, after.categories, response.input_tokens, response.output_tokens)
        return response


class ModeratedVision:
    """실기 모의고사 멀티모달 래퍼: 입력 이미지(성적·자해) → 중단, 출력 글 부적절 → 숨김."""

    def __init__(self, inner: Any, moderator: Moderator) -> None:
        self.inner = inner
        self.moderator = moderator
        self.provider = getattr(inner, "provider", None)
        # 같은 이미지(특징→글 두 번 보냄)는 한 번만 검사 (통과한 이미지 해시, 프로세스 메모리)
        self._passed: set[str] = set()

    async def generate(self, **kwargs: Any) -> Any:
        import hashlib

        images = kwargs.get("images") or []
        digest = hashlib.sha256(b"".join(images)).hexdigest() if images else ""
        if images and digest not in self._passed:
            before = await self.moderator.check(images=images)
            hit = tuple(c for c in before.categories if c in IMAGE_BLOCK)
            if hit:
                code = AI_SELF_HARM_RISK if any(c in SELF_HARM for c in hit) else AI_CONTENT_FLAGGED
                raise _blocked(code, hit)
            if len(self._passed) > 1000:
                self._passed.clear()
            self._passed.add(digest)
        response = await self.inner.generate(**kwargs)
        after = await self.moderator.check(texts=[json.dumps(response.data, ensure_ascii=False)])
        if after.flagged:
            code = (
                AI_SELF_HARM_RISK
                if any(c in SELF_HARM for c in after.categories)
                else AI_CONTENT_FLAGGED
            )
            raise _blocked(code, after.categories, response.input_tokens, response.output_tokens)
        return response


class ModeratedImageEditor:
    """v1.6.2 AI 수정본 이미지 래퍼: 생성 전(입력 사진·지시문)과 생성 후(결과 이미지) 모두 검사.

    입력: 성적·자해 분류 이미지 또는 자해 위험 지시문 → 보내지 않음(called=False, 비용 없음).
    출력: 성적·자해 분류 → 결과를 저장·표시하지 않음. 폭력 묘사는 미술 주제일 수 있어 통과."""

    def __init__(self, inner: Any, moderator: Moderator) -> None:
        self.inner = inner
        self.moderator = moderator
        self.model_name = inner.model_name

    @staticmethod
    def _error(code: str, cats: tuple[str, ...], *, called: bool) -> Exception:
        from app.integrations.ai.openai_image import ImageEditError

        logger.warning("ai image blocked", extra={"code": code, "categories": list(cats)})
        return ImageEditError(code, "categories=" + ",".join(cats), retryable=False, called=called)

    async def _check_images(self, images: list[bytes]) -> tuple[str | None, tuple[str, ...]]:
        try:
            result = await self.moderator.check(images=images)
        except LlmError:
            from app.integrations.ai.openai_image import ImageEditError

            raise ImageEditError(
                "MODERATION_UNAVAILABLE", "Moderation request failed", retryable=True, called=False
            ) from None
        hit = tuple(c for c in result.categories if c in IMAGE_BLOCK)
        if not hit:
            return None, ()
        return (AI_SELF_HARM_RISK if any(c in SELF_HARM for c in hit) else AI_CONTENT_FLAGGED), hit

    async def edit(self, *, images: list[Any], prompt: str, size: str, user_key: str) -> Any:
        code, hit = await self._check_images([i.data for i in images])
        if code:
            raise self._error(code, hit, called=False)
        try:
            text = await self.moderator.check(texts=[prompt])
        except LlmError:
            from app.integrations.ai.openai_image import ImageEditError

            raise ImageEditError(
                "MODERATION_UNAVAILABLE", "Moderation request failed", retryable=True, called=False
            ) from None
        risk = tuple(c for c in text.categories if c in SELF_HARM)
        if risk:
            raise self._error(AI_SELF_HARM_RISK, risk, called=False)
        result = await self.inner.edit(images=images, prompt=prompt, size=size, user_key=user_key)
        code, hit = await self._check_images([result.image])
        if code:
            err = self._error(code, hit, called=True)
            # v1.6.3 결과는 버리지만 이미 과금된 호출 → 응답 토큰으로 비용을 기록하게 넘긴다
            err.result = result  # type: ignore[attr-defined]
            raise err
        return result

"""OpenAI 멀티모달 호출 (v1.6, 이미지 + 지시문 → 구조화 JSON). `VisionLlm`의 두 번째 구현.

왜 OpenAI인가 (2026-12-02 공식 약관 확인, docs/ai-provider-minors-v1.6.md):
- Gemini API 약관 "Age Requirements"와 Google Cloud Service Specific Terms §20(d)(Vertex AI)는
  18세 미만이 이용할 가능성이 높은 서비스에서 사용을 금지한다
  → 고등학생 서비스인 ART MATE 운영에 못 쓴다.
- OpenAI Services Agreement §3.3(c)는 "보호자 동의 없이" 미성년자가 쓰게 하는 것을 금지한다 → 보호자
  확인을 받은 만 14~17세·성인만 요청할 수 있게 한다 (ai_consent_policy).

기존 `app.integrations.ai.openai_llm`과 같은 규칙: Responses API, Structured Outputs(strict),
`store: false`, 키는 Authorization 헤더로만, 요청·응답 본문은 로그에 남기지 않는다.
"""

from __future__ import annotations

import base64
import json
import logging
import time
from typing import Any

import httpx

from app.core.config import Settings
from app.integrations.ai.gemini import LlmError
from app.integrations.ai.openai_llm import _error_fields, to_strict_schema
from app.mock_exam_analysis.gemini_vision import VisionResponse

logger = logging.getLogger(__name__)

SCHEMA_NAME = "artmate_mock_exam"


class OpenAiVisionClient:
    provider = "openai"

    def __init__(
        self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        if settings.openai_api_key is None or not settings.openai_api_key.get_secret_value():
            raise ValueError("OPENAI_API_KEY is not set")
        self._key = settings.openai_api_key.get_secret_value()
        self._url = f"{str(settings.openai_api_base).rstrip('/')}/responses"
        self._timeout = settings.mock_exam_gemini_timeout_seconds
        self._max_output = settings.mock_exam_max_output_tokens
        self._effort = settings.mock_exam_openai_reasoning_effort
        self._transport = transport

    def _body(
        self, model: str, system: str, prompt: str, images: list[bytes], schema: dict[str, Any]
    ) -> dict[str, Any]:
        content: list[dict[str, Any]] = [
            {
                "type": "input_image",
                "image_url": "data:image/jpeg;base64," + base64.b64encode(img).decode(),
                "detail": "high",
            }
            for img in images
        ]
        content.append({"type": "input_text", "text": prompt})
        body: dict[str, Any] = {
            "model": model,
            "instructions": system,
            "input": [{"role": "user", "content": content}],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": SCHEMA_NAME,
                    "schema": to_strict_schema(schema),
                    "strict": True,
                }
            },
            "reasoning": {"effort": self._effort},
            "max_output_tokens": self._max_output,
            "store": False,
        }
        # v1.6.1 남용 감지용 사용자 식별자 (ID 해시, Worker가 작업마다 설정)
        from app.integrations.ai.safety import current_safety_identifier

        if sid := current_safety_identifier():
            body["safety_identifier"] = sid
        return body

    async def generate(
        self,
        *,
        model: str,
        system: str,
        prompt: str,
        images: list[bytes],
        schema: dict[str, Any],
        temperature: float = 0.2,  # 추론 모델은 temperature를 받지 않아 보내지 않는다
    ) -> VisionResponse:
        body = self._body(model, system, prompt, images, schema)
        headers = {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}
        started = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as c:
                response = await c.post(self._url, json=body, headers=headers)
        except httpx.TimeoutException:
            raise LlmError("LLM_TIMEOUT", "OpenAI request timed out", retryable=True) from None
        except httpx.HTTPError as exc:
            logger.warning("openai vision request failed", extra={"error_type": type(exc).__name__})
            raise LlmError(
                "LLM_UNAVAILABLE", "OpenAI request failed", retryable=True, called=False
            ) from None
        latency = int((time.monotonic() - started) * 1000)
        status = response.status_code
        if status >= 400:
            err_code, err_type = _error_fields(response)
            logger.warning(
                "openai vision error",
                extra={"status": status, "model": model, "error_code": err_code},
            )
            detail = f"{status} {err_code or err_type or ''}".strip()
            if status == 429 and err_code == "insufficient_quota":
                # 크레딧 부족: 자동 결제·재시도 없이 멈춘다
                raise LlmError("LLM_QUOTA_EXCEEDED", f"OpenAI quota ({detail})", retryable=False)
            if status == 429:
                err = LlmError("LLM_RATE_LIMITED", f"OpenAI rate limit ({detail})", retryable=True)
                err.retry_after = None  # type: ignore[attr-defined]
                err.quota_id = None  # type: ignore[attr-defined]
                raise err
            if status >= 500:
                raise LlmError("LLM_UNAVAILABLE", f"OpenAI responded {detail}", retryable=True)
            if status in (401, 403):
                raise LlmError(
                    "LLM_AUTH_FAILED", f"OpenAI key rejected ({detail})", retryable=False
                )
            if status == 404:
                raise LlmError("LLM_MODEL_NOT_FOUND", f"Model {model} not found", retryable=False)
            raise LlmError("LLM_BAD_REQUEST", f"OpenAI responded {detail}", retryable=False)
        try:
            data = response.json()
        except ValueError:
            raise LlmError("LLM_INVALID_RESPONSE", "non-JSON", retryable=True) from None
        usage = data.get("usage") or {}
        in_tok = int(usage.get("input_tokens") or 0)
        out_tok = int(usage.get("output_tokens") or 0)  # 추론 토큰 포함

        def fail(code: str, msg: str, retryable: bool) -> LlmError:
            err = LlmError(code, msg, retryable=retryable)
            err.input_tokens, err.output_tokens = in_tok, out_tok
            return err

        state = data.get("status")
        if state == "incomplete":
            reason = (data.get("incomplete_details") or {}).get("reason")
            if reason == "max_output_tokens":
                raise fail("LLM_OUTPUT_TRUNCATED", "Output hit the token limit", True)
            raise fail("LLM_BLOCKED", f"Generation stopped ({reason})", False)
        if state == "failed":
            raise fail("LLM_UNAVAILABLE", "OpenAI response failed", True)
        texts: list[str] = []
        for item in data.get("output") or []:
            if item.get("type") != "message":
                continue
            for part in item.get("content") or []:
                if part.get("type") == "refusal":
                    raise fail("LLM_BLOCKED", "Model refused", False)
                if part.get("type") == "output_text":
                    texts.append(part.get("text", ""))
        text = "".join(texts)
        if not text.strip():
            raise fail("LLM_EMPTY_RESPONSE", "OpenAI returned empty text", True)
        try:
            parsed = json.loads(text)
        except ValueError:
            raise fail("LLM_INVALID_JSON", "Response was not valid JSON", True) from None
        if not isinstance(parsed, dict):
            raise fail("LLM_INVALID_JSON", "Response JSON is not an object", True)
        return VisionResponse(parsed, in_tok, out_tok, latency, model)


def build_vision(settings: Settings) -> Any:
    """설정된 공급자의 클라이언트. 배포 환경에서는 Gemini를 만들지 않는다 (연령 약관)."""
    if settings.mock_exam_provider == "openai":
        return OpenAiVisionClient(settings)
    if settings.is_deployed:
        raise ValueError("Gemini is not allowed in deployed environments (age terms)")
    from app.mock_exam_analysis.gemini_vision import GeminiVisionClient

    return GeminiVisionClient(settings)

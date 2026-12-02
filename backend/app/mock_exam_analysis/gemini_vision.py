"""Gemini 멀티모달 호출 (이미지 + 지시문 → 구조화 JSON).

기존 `app.integrations.ai.gemini`와 같은 규칙: httpx 직접 호출, 키는 헤더로만, 요청·응답 본문은
로그에
남기지 않는다, 오류는 LlmError 코드로. 여기서는 이미지 입력·호출마다 모델 지정·응답 시간을 더한다.

비용은 PRICES(USD / 100만 토큰, 2026-12-01 Google AI Studio 가격표 기준 '추정')로 계산한다.
가격표에 없는 모델은 가장 비싼 단가로 계산해 예산 상한이 느슨해지지 않게 한다.
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

import httpx

from app.core.config import Settings
from app.integrations.ai.gemini import LlmError

logger = logging.getLogger(__name__)

# (입력, 출력) USD per 1M tokens. 출력에는 사고(thinking) 토큰 포함. 2026-12-01 확인 (일부는 요약본
# 기준)
PRICES: dict[str, tuple[Decimal, Decimal]] = {
    "gemini-3.8-flash": (Decimal("0.75"), Decimal("3.75")),
    "gemini-3.6-flash": (Decimal("0.75"), Decimal("3.75")),
    "gemini-3-flash-preview": (Decimal("0.50"), Decimal("3.00")),
    "gemini-3.5-flash-lite": (Decimal("0.30"), Decimal("2.50")),
    "gemini-3.1-flash-lite": (Decimal("0.25"), Decimal("1.50")),
    "gemini-2.5-flash-lite": (Decimal("0.10"), Decimal("0.40")),
    "gemini-3.1-pro-preview": (Decimal("2.00"), Decimal("12.00")),
    "gemini-4-hydrogen": (Decimal("1.50"), Decimal("7.50")),
    "gemini-4-neon": (Decimal("3.00"), Decimal("15.00")),
    "gemini-4-carbon": (Decimal("4.00"), Decimal("20.00")),
    "gemini-4-argon": (Decimal("4.00"), Decimal("20.00")),
    # v1.6 OpenAI (2026-12-02 developers.openai.com/api/docs/pricing, Standard, 272K 이하 입력)
    "gpt-6.1-terra": (Decimal("1.00"), Decimal("5.00")),
    "gpt-6-luna": (Decimal("0.10"), Decimal("0.50")),
}
FALLBACK_PRICE = (Decimal("4.00"), Decimal("20.00"))


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> Decimal:
    price_in, price_out = PRICES.get(model, FALLBACK_PRICE)
    cost = (price_in * input_tokens + price_out * output_tokens) / Decimal(1_000_000)
    return cost.quantize(Decimal("0.000001"))


@dataclass(frozen=True, slots=True)
class VisionResponse:
    data: dict[str, Any]
    input_tokens: int
    output_tokens: int
    latency_ms: int
    model: str

    @property
    def cost(self) -> Decimal:
        return estimate_cost(self.model, self.input_tokens, self.output_tokens)


def _rate_limited(response: httpx.Response) -> LlmError:
    """429: 다시 시도해도 되는 시각(retryDelay)과 할당량 종류(quotaId)를 붙인다.

    분당 한도(짧게 기다리면 됨)와 하루 한도(다음 날 이어서)를 구분하는 데 쓴다."""
    err = LlmError("LLM_RATE_LIMITED", "Gemini rate limit", retryable=True)
    err.retry_after = None  # type: ignore[attr-defined]
    err.quota_id = None  # type: ignore[attr-defined]
    try:
        details = (response.json().get("error") or {}).get("details") or []
    except ValueError:
        details = []
    for d in details:
        if d.get("@type", "").endswith("RetryInfo") and d.get("retryDelay"):
            with contextlib.suppress(ValueError):
                err.retry_after = float(str(d["retryDelay"]).rstrip("s"))  # type: ignore[attr-defined]
        for v in d.get("violations") or []:
            err.quota_id = err.quota_id or v.get("quotaId")  # type: ignore[attr-defined]
    return err


class VisionLlm(Protocol):
    async def generate(
        self,
        *,
        model: str,
        system: str,
        prompt: str,
        images: list[bytes],
        schema: dict[str, Any],
        temperature: float = 0.2,
    ) -> VisionResponse: ...


class GeminiVisionClient:
    def __init__(
        self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        if settings.gemini_api_key is None:
            raise ValueError("GEMINI_API_KEY is not set")
        self._key = settings.gemini_api_key.get_secret_value()
        self._base = str(settings.gemini_api_base).rstrip("/")
        self._timeout = settings.mock_exam_gemini_timeout_seconds
        self._max_output = settings.mock_exam_max_output_tokens
        self._transport = transport
        self._thinking = settings.mock_exam_thinking_level

    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self._key, "Content-Type": "application/json"}

    async def list_models(self) -> list[dict[str, Any]]:
        """사용 가능한 모델 (generateContent 지원만). 무료 호출."""
        out: list[dict[str, Any]] = []
        token = None
        async with httpx.AsyncClient(timeout=30, transport=self._transport) as client:
            for _ in range(10):
                params = {"pageSize": 200} | ({"pageToken": token} if token else {})
                r = await client.get(f"{self._base}/models", headers=self._headers(), params=params)
                if r.status_code >= 400:
                    raise LlmError(
                        "LLM_BAD_REQUEST", f"models list {r.status_code}", retryable=False
                    )
                data = r.json()
                for m in data.get("models", []):
                    if "generateContent" in m.get("supportedGenerationMethods", []):
                        out.append(
                            {
                                "id": m["name"].removeprefix("models/"),
                                "display": m.get("displayName"),
                                "input_limit": m.get("inputTokenLimit"),
                                "output_limit": m.get("outputTokenLimit"),
                                "thinking": m.get("thinking"),
                            }
                        )
                token = data.get("nextPageToken")
                if not token:
                    break
        return out

    async def generate(
        self,
        *,
        model: str,
        system: str,
        prompt: str,
        images: list[bytes],
        schema: dict[str, Any],
        temperature: float = 0.2,
    ) -> VisionResponse:
        parts: list[dict[str, Any]] = [
            {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(img).decode()}}
            for img in images
        ]
        parts.append({"text": prompt})
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
                "maxOutputTokens": self._max_output,
                "temperature": temperature,
            },
        }
        if self._thinking:
            body["generationConfig"]["thinkingConfig"] = {"thinkingLevel": self._thinking}
        url = f"{self._base}/models/{model}:generateContent"
        started = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as c:
                response = await c.post(url, json=body, headers=self._headers())
        except httpx.TimeoutException:
            raise LlmError("LLM_TIMEOUT", "Gemini request timed out", retryable=True) from None
        except httpx.HTTPError as exc:
            logger.warning("gemini vision request failed", extra={"error_type": type(exc).__name__})
            raise LlmError(
                "LLM_UNAVAILABLE", "Gemini request failed", retryable=True, called=False
            ) from None
        latency = int((time.monotonic() - started) * 1000)
        status = response.status_code
        if status >= 400:
            logger.warning("gemini vision error", extra={"status": status, "model": model})
            if status == 429:
                raise _rate_limited(response)
            if status >= 500:
                raise LlmError("LLM_UNAVAILABLE", f"Gemini responded {status}", retryable=True)
            if status in (401, 403):
                raise LlmError("LLM_AUTH_FAILED", "Gemini API key rejected", retryable=False)
            if status == 404:
                raise LlmError("LLM_MODEL_NOT_FOUND", f"Model {model} not found", retryable=False)
            raise LlmError("LLM_BAD_REQUEST", f"Gemini responded {status}", retryable=False)
        try:
            data = response.json()
        except ValueError:
            raise LlmError("LLM_INVALID_RESPONSE", "non-JSON", retryable=True) from None
        usage = data.get("usageMetadata") or {}
        in_tok = int(usage.get("promptTokenCount") or 0)
        out_tok = int(usage.get("candidatesTokenCount") or 0) + int(
            usage.get("thoughtsTokenCount") or 0
        )

        def fail(code: str, msg: str, retryable: bool) -> LlmError:
            err = LlmError(code, msg, retryable=retryable)
            err.input_tokens, err.output_tokens = in_tok, out_tok
            return err

        if (data.get("promptFeedback") or {}).get("blockReason"):
            raise fail("LLM_BLOCKED", "Prompt blocked", False)
        candidates = data.get("candidates") or []
        if not candidates:
            raise fail("LLM_EMPTY_RESPONSE", "no candidates", True)
        finish = candidates[0].get("finishReason")
        if finish == "MAX_TOKENS":
            raise fail("LLM_OUTPUT_TRUNCATED", "Output hit the token limit", True)
        if finish not in (None, "STOP"):
            raise fail("LLM_BLOCKED", f"Generation stopped ({finish})", False)
        text = "".join(
            p.get("text", "")
            for p in (candidates[0].get("content") or {}).get("parts") or []
            if not p.get("thought")
        )
        try:
            parsed = json.loads(text)
        except ValueError:
            raise fail("LLM_INVALID_JSON", "Response was not valid JSON", True) from None
        if not isinstance(parsed, dict):
            raise fail("LLM_INVALID_JSON", "Response JSON is not an object", True)
        return VisionResponse(parsed, in_tok, out_tok, latency, model)

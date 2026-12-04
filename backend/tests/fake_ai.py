"""테스트용 STT·LLM·음성 다운로드 대체 구현.

실제 faster-whisper·Gemini·Storage를 호출하지 않는다.
"""

from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote, urlsplit

from app.integrations.ai.gemini import LlmError, LlmResponse
from app.integrations.ai.stt import SttError, TranscriptionResult, TranscriptSegment
from app.integrations.supabase.storage import StorageObjectNotFound
from app.services import stt_correction
from tests.fake_storage import FakeStorage

SEGMENTS = [
    "전체적으로 구도는 안정적으로 잘 잡았어.",
    "근데 오른쪽 사과의 명암이 너무 약해서 형태가 떠 보여.",
    "어두운 면을 한 톤 더 눌러주고 반사광은 조금만 남겨.",
    "다음 작품에서는 처음부터 큰 덩어리 명암을 먼저 잡자.",
]


def stt_result(texts: list[str] | None = None) -> TranscriptionResult:
    texts = texts or SEGMENTS
    return TranscriptionResult(
        language="ko",
        duration_ms=len(texts) * 4000,
        segments=[
            TranscriptSegment(index=i, start_ms=i * 4000, end_ms=i * 4000 + 3500, text=t)
            for i, t in enumerate(texts)
        ],
        engine="fake-whisper",
        model_name="small",
    )


@dataclass
class FakeStt:
    engine: str = "fake-whisper"
    model_name: str = "small"
    # 순서대로 꺼내 쓸 결과 (TranscriptionResult 또는 SttError). 비면 기본 결과
    outcomes: deque[Any] = field(default_factory=deque)
    calls: list[int] = field(default_factory=list)  # 받은 음성 크기

    def transcribe(
        self, audio: bytes, *, language: str, deadline: float, max_audio_seconds: int
    ) -> TranscriptionResult:
        self.calls.append(len(audio))
        outcome = self.outcomes.popleft() if self.outcomes else stt_result()
        if isinstance(outcome, SttError):
            raise outcome
        return outcome


def ai_json(**overrides: Any) -> str:
    data: dict[str, Any] = {
        "summary": "구도는 안정적이나 오른쪽 사과의 명암이 약해 형태가 떠 보인다.",
        "strengths": [
            {"text": "구도를 안정적으로 잡았다.", "category": "COMPOSITION", "evidence": [0]}
        ],
        "weaknesses": [
            {
                "text": "오른쪽 사과의 명암이 약해 형태가 떠 보인다.",
                "category": "VALUE",
                "evidence": [1],
            }
        ],
        "fixes": [
            {
                "text": "어두운 면을 한 톤 더 누르고 반사광은 조금만 남긴다.",
                "category": "VALUE",
                "evidence": [2],
            }
        ],
        "next_tips": [
            {"text": "처음부터 큰 덩어리 명암을 먼저 잡는다.", "category": "VALUE", "evidence": [3]}
        ],
        "weakness_categories": ["VALUE", "FORM"],
        "insufficient_content": False,
    }
    data.update(overrides)
    return json.dumps(data, ensure_ascii=False)


@dataclass
class FakeLlm:
    model_name: str = "gemini-3.1-flash-lite"
    # 순서대로: str(응답 JSON) 또는 LlmError. 비면 기본 응답
    outcomes: deque[Any] = field(default_factory=deque)
    prompts: list[str] = field(default_factory=list)
    # v1.2 STT 문맥 보정 호출은 별도 큐 (요약 응답 순서를 흐트러뜨리지 않게). 비면 "고칠 것 없음"
    correction_outcomes: deque[Any] = field(default_factory=deque)
    correction_prompts: list[str] = field(default_factory=list)

    async def generate(self, *, system: str, prompt: str, schema: dict[str, Any]) -> LlmResponse:
        if system == stt_correction.SYSTEM_INSTRUCTION:
            self.correction_prompts.append(prompt)
            outcome = (
                self.correction_outcomes.popleft()
                if self.correction_outcomes
                else json.dumps({"corrections": []})
            )
        else:
            self.prompts.append(prompt)
            outcome = self.outcomes.popleft() if self.outcomes else ai_json()
        if isinstance(outcome, LlmError):
            raise outcome
        return LlmResponse(
            text=outcome,
            input_tokens=120,
            output_tokens=80,
            finish_reason="STOP",
            model_name=self.model_name,
        )


@dataclass
class FakeFetcher:
    """FakeStorage가 만든 Signed URL에서 경로를 꺼내 메모리 객체를 돌려준다."""

    storage: FakeStorage
    urls: list[str] = field(default_factory=list)

    async def fetch(self, url: str, *, max_bytes: int) -> bytes:
        self.urls.append(url)
        path = unquote(urlsplit(url).path).split(f"/object/sign/{self.storage.bucket}/", 1)[1]
        if path not in self.storage.objects:
            raise StorageObjectNotFound("missing")
        return self.storage.objects[path]


# --------------------------------------------------------------------------- v1.3 AI 수정본


@dataclass
class FakeImageEditor:
    """OpenAI 이미지 수정 대체 (실제 호출·비용 없음). outcomes: bytes 결과 또는 ImageEditError."""

    model_name: str = "gpt-image-2.5-flare"
    outcomes: deque[Any] = field(default_factory=deque)
    calls: list[dict[str, Any]] = field(default_factory=list)

    async def edit(self, *, images, prompt: str, size: str, user_key: str):  # type: ignore[no-untyped-def]
        from app.integrations.ai.openai_image import ImageEditError, ImageEditResult
        from tests.fake_storage import image_bytes

        self.calls.append({"images": images, "prompt": prompt, "size": size, "user_key": user_key})
        outcome = self.outcomes.popleft() if self.outcomes else image_bytes("JPEG", (48, 64))
        if isinstance(outcome, ImageEditError):
            raise outcome
        return ImageEditResult(
            image=outcome,
            output_format="jpeg",
            input_tokens=1500,
            input_image_tokens=1200,
            input_text_tokens=300,
            output_tokens=1400,
            model_name=self.model_name,
        )


@dataclass
class FakeUploader:
    """Signed upload URL(FakeStorage 형식)로 올린 것처럼 메모리 Storage에 저장 (v1.3.1)."""

    storage: FakeStorage
    fail: bool = False
    urls: list[str] = field(default_factory=list)

    async def upload(self, url: str, data: bytes, *, content_type: str) -> None:
        from app.integrations.supabase.storage import StorageError

        self.urls.append(url)
        if self.fail:
            raise StorageError("simulated upload failure")
        marker = f"/object/upload/sign/{self.storage.bucket}/"
        path = unquote(urlsplit(url).path).split(marker, 1)[1]
        self.storage.objects[path] = data


# ------------------------------------------------------------- v1.5 실기 모의고사 (Gemini 멀티모달)


# 실제 응답처럼 작품마다 두드러진 특징 몇 개만 OBSERVED (prompts.MAX_OBSERVED 이하)
FAKE_DEFAULT_OBSERVED = frozenset(
    {
        "color.high_saturation",
        "tone.strong_value_contrast",
        "comp.diagonal_dynamic",
        "place.overlap_layering",
        "transform.cut_or_cross_section",
        "texture.glossy_reflective",
    }
)


@dataclass
class FakeVision:
    """GeminiVisionClient 대체 (실제 호출 없음). 지시문의 특징 목록을 읽어 결정적으로 답한다.

    - observe: 특징 키 → OBSERVED로 답할 이미지 조건 (기본: 모든 이미지에서 OBSERVED)
    - feedback_outcomes: 피드백 응답 앞쪽에 끼워 넣을 dict (검증 실패 재시도 확인용)
    - fail_codes: 차례로 LlmError를 던질 코드
    """

    observe: dict[str, Any] = field(default_factory=dict)
    feedback_outcomes: list[dict[str, Any]] = field(default_factory=list)
    fail_codes: list[str] = field(default_factory=list)
    rate_limits: list[float] = field(default_factory=list)  # 429의 retry_after (초)
    discovery_all_subject: bool = False  # 공통 후보가 모두 출제 소재 관련인 경우
    calls: list[dict[str, Any]] = field(default_factory=list)

    async def generate(self, *, model, system, prompt, images, schema, temperature=0.2):  # type: ignore[no-untyped-def]
        import hashlib
        import re

        from app.integrations.ai.gemini import LlmError
        from app.mock_exam_analysis import prompts as p
        from app.mock_exam_analysis.gemini_vision import VisionResponse

        self.calls.append(
            {"model": model, "schema": schema, "images": len(images), "prompt": prompt}
        )
        if self.rate_limits:
            # 무료 할당량 흉내: 짧은 retry = 분당 한도, 긴 retry = 하루 한도
            err = LlmError("LLM_RATE_LIMITED", "fake 429", retryable=True)
            err.retry_after = self.rate_limits.pop(0)  # type: ignore[attr-defined]
            err.quota_id = "GenerateRequestsPerDayPerProjectPerModel-FreeTier"  # type: ignore[attr-defined]
            raise err
        if self.fail_codes:
            raise LlmError(self.fail_codes.pop(0), "fake failure", retryable=False)
        digest = hashlib.sha256(images[0]).hexdigest() if images else ""
        if schema is p.FEATURE_SCHEMA:
            keys = re.findall(r"^- (\S+) \(", prompt, flags=re.M)
            features = []
            for k in keys:
                rule = self.observe.get(k, k in FAKE_DEFAULT_OBSERVED)
                seen = rule(digest) if callable(rule) else rule
                obs = (
                    "OBSERVED" if seen is True else "NOT_OBSERVED" if seen is False else "UNCERTAIN"
                )
                features.append(
                    {
                        "key": k,
                        "observation": obs,
                        "evidence": f"{k} 근거: 화면 중앙",
                        "region": "중앙",
                    }
                )
            data = {"subject_matter": "과일과 도구", "features": features, "new_features": []}
        elif schema is p.DISCOVERY_SCHEMA and self.discovery_all_subject:
            data = {
                "candidates": [
                    {
                        "name": "감귤 소재",
                        "definition": "감귤류가 나온다",
                        "category": "OTHER",
                        "why_common": "출제 소재",
                        "subject_specific": True,
                    }
                ]
            }
        elif schema is p.DISCOVERY_SCHEMA:
            data = {
                "candidates": [
                    {
                        "name": "띠 형태의 리듬 반복",
                        "definition": "길고 얇은 띠가 화면에 반복적으로 등장한다",
                        "category": "PLACEMENT",
                        "why_common": "여러 작품에서 반복",
                        "subject_specific": False,
                    },
                    {
                        "name": "감귤 소재",
                        "definition": "감귤류 과일이 등장한다",
                        "category": "OTHER",
                        "why_common": "출제 소재",
                        "subject_specific": True,
                    },
                ]
            }
        elif schema is p.TREND_SCHEMA:
            keys = re.findall(r"^- (\S+): ", prompt, flags=re.M)
            data = {
                "tags": ["강한 명암 대비", "역동적 구도"],
                "summary": "합격작에서 강한 명암 대비와 역동적인 구성이 반복적으로 관찰됩니다.",
                "used_feature_keys": keys[:2],
            }
        else:  # FEEDBACK_SCHEMA
            if self.feedback_outcomes:
                data = self.feedback_outcomes.pop(0)
            else:
                ctx = prompt.split("[분석 결과 JSON]\n", 1)[1]
                import json as _json

                c = _json.loads(ctx)["comparison"]
                data = {
                    "common_traits": "합격작들은 주제부에 강한 명암 대비를 두고 "
                    "화면 전체에 흐름을 만들었습니다.",
                    "similarities": "내 작품도 중앙의 주제부에 밝고 어두운 차이를 "
                    "크게 두어 시선을 모았습니다.",
                    "differences": "합격작에 비해 소재 배치가 수평적이어서 "
                    "흐름이 조금 정적으로 보입니다.",
                    "suggestions": "소재 하나를 대각선 방향으로 기울여 "
                    "화면에 움직임을 더해 보세요.",
                    "similar_keys": [x["key"] for x in c["shared"]][:3],
                    "different_keys": [x["key"] for x in c["missing"]][:3],
                }
                common = _json.loads(ctx)["exam_common_features"]
                data["sections"] = {
                    "traits": {
                        "keywords": ["강한 명암 대비", "화면 흐름"],
                        "items": [
                            {
                                "key": f["key"],
                                "title": f["label"][:15],
                                "description": "합격작들은 주제부에 이 표현을 뚜렷하게 썼어요.",
                            }
                            for f in common[:2]
                        ],
                    },
                    "strengths": {
                        "keywords": ["명암 대비"],
                        "items": [
                            {
                                "key": x["key"],
                                "title": x["label"][:15],
                                "observation": "중앙 주제부에 밝고 어두운 차이를 크게 두었어요.",
                                "common_point": "합격작처럼 시선이 주제부로 모여요.",
                            }
                            for x in c["shared"][:2]
                        ],
                    },
                    "improve": {
                        "keywords": ["대각선 배치"],
                        "improvements": [
                            {
                                "key": x["key"],
                                "title": x["label"][:15],
                                "observation": "소재 배치가 수평적이라 흐름이 정적으로 보여요.",
                                "actions": ["소재 하나를 대각선 방향으로 기울여 보세요."],
                            }
                            for x in c["missing"][:2]
                        ],
                        "strengths_to_keep": [],
                    },
                }
        return VisionResponse(data, 1200, 400, 50, model)

"""v1.6.1 청소년 안전장치 단위 테스트 (Moderation 래퍼, safety_identifier) — 실제 호출 없음."""

import json
from typing import Any

import httpx
import pytest

from app.integrations.ai.gemini import LlmError, LlmResponse
from app.integrations.ai.safety import (
    AI_CONTENT_FLAGGED,
    AI_SELF_HARM_RISK,
    ModeratedLlm,
    ModeratedVision,
    Moderator,
    current_safety_identifier,
    current_user_key,
)
from app.mock_exam_analysis.gemini_vision import VisionResponse
from tests.conftest import make_settings


def _moderator(flags: list[dict[str, Any]], seen: list[dict[str, Any]] | None = None) -> Moderator:
    """요청 순서대로 flags[i]를 돌려준다: {"flagged": bool, "categories": {...}}."""
    calls = iter(flags)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if seen is not None:
            seen.append(body)
        assert body["model"] == "omni-moderation-latest"
        return httpx.Response(200, json={"results": [next(calls)]})

    return Moderator(make_settings(openai_api_key="k"), transport=httpx.MockTransport(handler))


CLEAN = {"flagged": False, "categories": {"self-harm": False}}


class _Llm:
    model_name = "gpt-test"

    def __init__(self) -> None:
        self.called = 0

    async def generate(self, *, system: str, prompt: str, schema: dict[str, Any]) -> LlmResponse:
        self.called += 1
        return LlmResponse(
            text='{"summary": "ok"}',
            input_tokens=10,
            output_tokens=5,
            finish_reason="STOP",
            model_name=self.model_name,
        )


async def test_clean_output_passes() -> None:
    llm = _Llm()
    out = await ModeratedLlm(llm, _moderator([CLEAN, CLEAN])).generate(
        system="s", prompt="p", schema={}
    )
    assert out.text == '{"summary": "ok"}' and llm.called == 1


async def test_flagged_output_is_hidden() -> None:
    flagged = {"flagged": True, "categories": {"harassment": True}}
    with pytest.raises(LlmError) as e:
        await ModeratedLlm(_Llm(), _moderator([CLEAN, flagged])).generate(
            system="s", prompt="p", schema={}
        )
    assert e.value.code == AI_CONTENT_FLAGGED and not e.value.retryable
    assert "harassment" in str(e.value) and e.value.output_tokens == 5


async def test_self_harm_input_stops_before_ai_call() -> None:
    llm = _Llm()
    risk = {"flagged": True, "categories": {"self-harm/intent": True}}
    with pytest.raises(LlmError) as e:
        await ModeratedLlm(llm, _moderator([risk])).generate(system="s", prompt="p", schema={})
    assert e.value.code == AI_SELF_HARM_RISK and llm.called == 0


async def test_moderation_failure_fails_closed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    m = Moderator(make_settings(openai_api_key="k"), transport=httpx.MockTransport(handler))
    with pytest.raises(LlmError) as e:
        await ModeratedLlm(_Llm(), m).generate(system="s", prompt="p", schema={})
    assert e.value.code == "MODERATION_UNAVAILABLE" and e.value.retryable


class _Vision:
    provider = "openai"

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data
        self.called = 0

    async def generate(self, **kwargs: Any) -> VisionResponse:
        self.called += 1
        return VisionResponse(self.data, 10, 5, 100, kwargs["model"])


async def test_vision_blocks_sexual_image_but_not_violent_art() -> None:
    v = _Vision({"similarities": "좋아요"})
    sexual = {"flagged": True, "categories": {"sexual": True}}
    with pytest.raises(LlmError) as e:
        await ModeratedVision(v, _moderator([sexual])).generate(
            model="m", system="s", prompt="p", images=[b"img"], schema={}
        )
    assert e.value.code == AI_CONTENT_FLAGGED and v.called == 0
    # 칼·폭력 묘사 그림은 미술 주제일 수 있어 입력 단계에서 막지 않음
    violent = {"flagged": True, "categories": {"violence/graphic": True}}
    seen: list[dict[str, Any]] = []
    out = await ModeratedVision(v, _moderator([violent, CLEAN], seen)).generate(
        model="m", system="s", prompt="p", images=[b"img"], schema={}
    )
    assert out.data == {"similarities": "좋아요"}
    assert seen[0]["input"][0]["type"] == "image_url"
    assert seen[1]["input"][0]["type"] == "text"


async def test_safety_identifier_is_hash_and_scoped() -> None:
    assert current_safety_identifier() is None
    token = current_user_key.set("user-123")
    try:
        sid = current_safety_identifier()
        assert sid and "user-123" not in sid and len(sid) == 64
    finally:
        current_user_key.reset(token)
    assert current_safety_identifier() is None


async def test_openai_bodies_carry_safety_identifier() -> None:
    from app.integrations.ai.openai_llm import OpenAiClient
    from app.mock_exam_analysis.openai_vision import OpenAiVisionClient

    s = make_settings(openai_api_key="k")
    token = current_user_key.set("u1")
    try:
        assert "safety_identifier" in OpenAiClient(s)._body("s", "p", {"type": "object"})
        body = OpenAiVisionClient(s)._body("m", "s", "p", [], {"type": "object"})
        assert body["safety_identifier"] == current_safety_identifier()
    finally:
        current_user_key.reset(token)
    assert "safety_identifier" not in OpenAiClient(s)._body("s", "p", {"type": "object"})


class _Editor:
    model_name = "gpt-image-test"

    def __init__(self) -> None:
        self.called = 0

    async def edit(self, *, images, prompt, size, user_key):  # type: ignore[no-untyped-def]
        from app.integrations.ai.openai_image import ImageEditResult

        self.called += 1
        return ImageEditResult(b"out", "jpeg", 10, 5, 5, 20, self.model_name)


async def test_image_editor_checks_before_and_after() -> None:
    from app.integrations.ai.openai_image import EditImage, ImageEditError
    from app.integrations.ai.safety import ModeratedImageEditor

    img = [EditImage(b"in", "image/jpeg", "a.jpg")]
    kw = {"images": img, "prompt": "명암을 강하게", "size": "1024x1024", "user_key": "u"}
    # 통과: 입력 이미지·지시문·결과 이미지 세 번 검사
    editor = _Editor()
    seen: list[dict[str, Any]] = []
    out = await ModeratedImageEditor(editor, _moderator([CLEAN, CLEAN, CLEAN], seen)).edit(**kw)
    assert out.image == b"out" and editor.called == 1 and len(seen) == 3
    # 입력 사진이 성적 분류 → 보내지 않음 (비용 없음)
    editor = _Editor()
    sexual = {"flagged": True, "categories": {"sexual": True}}
    with pytest.raises(ImageEditError) as e:
        await ModeratedImageEditor(editor, _moderator([sexual])).edit(**kw)
    assert e.value.code == AI_CONTENT_FLAGGED and not e.value.called and editor.called == 0
    # 결과 이미지가 걸리면 저장·표시하지 않음
    editor = _Editor()
    with pytest.raises(ImageEditError) as e:
        await ModeratedImageEditor(editor, _moderator([CLEAN, CLEAN, sexual])).edit(**kw)
    assert e.value.code == AI_CONTENT_FLAGGED and e.value.called and editor.called == 1
    # 지시문에 자해 위험 → 중단
    risk = {"flagged": True, "categories": {"self-harm": True}}
    with pytest.raises(ImageEditError) as e:
        await ModeratedImageEditor(_Editor(), _moderator([CLEAN, risk])).edit(**kw)
    assert e.value.code == AI_SELF_HARM_RISK


async def test_vision_moderates_same_image_once() -> None:
    v = _Vision({"similarities": "좋아요"})
    seen: list[dict[str, Any]] = []
    wrapped = ModeratedVision(v, _moderator([CLEAN, CLEAN, CLEAN], seen))
    for _ in range(2):
        await wrapped.generate(model="m", system="s", prompt="p", images=[b"img"], schema={})
    # 이미지 1회 + 출력 글 2회
    assert [p["input"][0]["type"] for p in seen] == ["image_url", "text", "text"]

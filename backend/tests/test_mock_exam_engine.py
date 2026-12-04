"""v1.5 합격작 분석 엔진 (DB·외부 호출 없음).

전처리·OpenCV 지표·자체 통계·응답 검증·Gemini 클라이언트."""

from __future__ import annotations

import io
import json
from decimal import Decimal

import cv2
import httpx
import numpy as np
import pytest
from PIL import Image

from app.integrations.ai.gemini import LlmError
from app.mock_exam_analysis import aggregate, imaging, metrics, prompts
from app.mock_exam_analysis.gemini_vision import FALLBACK_PRICE, GeminiVisionClient, estimate_cost
from app.mock_exam_analysis.taxonomy import BY_KEY, FEATURES
from tests.conftest import make_settings


def _png(rgb: np.ndarray, mode: str = "RGB", exif_orientation: int | None = None) -> bytes:
    img = Image.fromarray(rgb)
    if mode == "RGBA":
        img = img.convert("RGBA")
        a = np.array(img)
        a[: a.shape[0] // 4, :, 3] = 0  # 위쪽 1/4 투명
        img = Image.fromarray(a, "RGBA")
    buf = io.BytesIO()
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        img.save(buf, format="JPEG", exif=exif)
    else:
        img.save(buf, format="PNG")
    return buf.getvalue()


def _artwork(w: int = 1200, h: int = 900, seed: int = 0) -> np.ndarray:
    """흰 바탕에 색 도형 — 작품 대용."""
    rng = np.random.default_rng(seed)
    img = np.full((h, w, 3), 245, np.uint8)
    for _ in range(12):
        color = tuple(int(c) for c in rng.integers(0, 255, 3))
        x, y = int(rng.integers(0, w)), int(rng.integers(0, h))
        cv2.circle(img, (x, y), int(rng.integers(30, 160)), color, -1)
        cv2.line(img, (x, y), (int(rng.integers(0, w)), int(rng.integers(0, h))), (20, 20, 20), 6)
    return img


def test_prepare_keeps_original_and_records_quality() -> None:
    data = _png(_artwork())
    p = imaging.prepare(data, max_side=800)
    assert max(p.rgb.shape[:2]) == 800
    assert p.sha256 == imaging.sha256(data)  # 원본 해시 (원본은 바꾸지 않음)
    assert set(p.quality) >= {"sharpness", "mean_luminance", "flags", "paper"}
    assert p.usable


def test_transparent_png_is_composited_on_white_and_exif_rotated() -> None:
    p = imaging.prepare(_png(_artwork(), mode="RGBA"))
    assert p.rgb[5, p.rgb.shape[1] // 2].tolist() == [255, 255, 255]
    rotated = imaging.prepare(_png(_artwork(1200, 900), exif_orientation=6))
    assert rotated.rgb.shape[0] > rotated.rgb.shape[1]  # 세로로 돌아감


def test_unreadable_and_tiny_images_rejected() -> None:
    with pytest.raises(imaging.ImageInvalid) as e:
        imaging.prepare(b"not an image")
    assert e.value.code == "IMAGE_UNREADABLE"
    with pytest.raises(imaging.ImageInvalid) as e:
        imaging.prepare(_png(_artwork(300, 200)))
    assert e.value.code == "IMAGE_TOO_SMALL"


def test_photo_of_paper_is_detected_and_warped() -> None:
    """어두운 책상 위 종이를 비스듬히 찍은 사진 → 사각형 검출·원근 보정."""
    art = _artwork(800, 600)
    canvas = np.full((1100, 1400, 3), 40, np.uint8)
    src = np.float32([[0, 0], [800, 0], [800, 600], [0, 600]])
    dst = np.float32([[220, 160], [1180, 220], [1130, 930], [260, 880]])
    m = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(art, m, (1400, 1100), borderValue=(40, 40, 40))
    mask = cv2.warpPerspective(np.full((600, 800), 255, np.uint8), m, (1400, 1100))
    canvas[mask > 0] = warped[mask > 0]
    p = imaging.prepare(_png(canvas))
    assert p.quality["paper"] == "QUAD"
    # 보정 결과가 원래 작품과 비슷: 가로세로 비율, 어두운 영역 비율(책상이 거의 남지 않음)
    h, w = p.rgb.shape[:2]
    assert abs(w / h - 800 / 600) < 0.12
    truth = imaging.prepare(_png(art))
    dark = lambda x: float((x.mean(axis=2) < 60).mean())  # noqa: E731
    assert dark(p.rgb) - dark(truth.rgb) < 0.03


def test_blurry_and_dark_images_are_flagged() -> None:
    blurry = cv2.GaussianBlur(_artwork(), (61, 61), 30)
    assert "BLURRY" in imaging.prepare(_png(blurry)).quality["flags"]
    dark = (_artwork() * 0.1).astype(np.uint8)
    assert "TOO_DARK" in imaging.prepare(_png(dark)).quality["flags"]


def test_near_duplicate_detects_recrop_but_not_different_work() -> None:
    a = _artwork(seed=1)
    crop = cv2.resize(a[20:-20, 25:-25], (1200, 900))
    other = _artwork(seed=2)
    ha, hc, ho = (imaging.prepare(_png(x)).dhash for x in (a, crop, other))
    assert imaging.near_duplicate(ha, hc)
    assert not imaging.near_duplicate(ha, ho)


def test_metrics_are_bounded_reproducible_and_versioned() -> None:
    p = imaging.prepare(_png(_artwork(seed=3)))
    m1, rel = metrics.extract(p.rgb, p.quality)
    m2, _ = metrics.extract(p.rgb, p.quality)
    assert m1 == m2  # k-means 시드 고정 → 재현 가능
    assert m1["version"] == metrics.METRICS_VERSION
    kv = metrics.key_values(m1)
    assert set(kv) == set(metrics.KEY_METRICS)
    for name, value in kv.items():
        if name not in ("hue_entropy_bits", "palette_contrast_lab", "lbp_entropy_bits"):
            assert 0.0 <= value <= 1.0, name
    assert rel["composition"] in ("HIGH", "MEDIUM", "LOW")
    # 채도가 높은 그림과 회색조 그림의 차이를 잡는다
    gray = cv2.cvtColor(cv2.cvtColor(_artwork(seed=3), cv2.COLOR_RGB2GRAY), cv2.COLOR_GRAY2RGB)
    g = imaging.prepare(_png(gray))
    assert (
        metrics.key_values(metrics.extract(g.rgb, g.quality)[0])["saturation_mean"]
        < kv["saturation_mean"]
    )


def test_taxonomy_keys_are_unique_and_related_metrics_exist() -> None:
    keys = [f.key for f in FEATURES]
    assert len(keys) == len(set(keys))
    for f in FEATURES:
        assert set(f.related_metrics) <= set(metrics.KEY_METRICS), f.key


# ---------------------------------------------------------------------------- 자체 통계


def _work(
    i: int, obs: dict[str, str], values: dict[str, float] | None = None
) -> aggregate.WorkAnalysis:
    return aggregate.WorkAnalysis(
        work_id=f"w{i}",
        features={
            k: {"observation": v, "evidence": f"근거 {i}", "region": "중앙"} for k, v in obs.items()
        },
        key_values=values or {"saturation_mean": 0.3 + i / 100},
        reliability={"color": "HIGH"},
    )


def test_exam_common_counts_in_python_and_uncertain_is_not_observed() -> None:
    works = [
        _work(1, {"a": "OBSERVED", "b": "UNCERTAIN"}),
        _work(2, {"a": "OBSERVED", "b": "OBSERVED"}),
        _work(3, {"a": "OBSERVED", "b": "NOT_OBSERVED"}),
        _work(4, {"a": "NOT_OBSERVED", "b": "UNCERTAIN"}),
    ]
    rows = {f.key: f for f in aggregate.exam_common(works, ["a", "b"], min_ratio=0.6, min_works=3)}
    assert (rows["a"].observed, rows["a"].valid, rows["a"].ratio, rows["a"].common) == (
        3,
        4,
        0.75,
        True,
    )
    assert rows["a"].observed_ids == ["w1", "w2", "w3"]
    assert (rows["b"].observed, rows["b"].uncertain, rows["b"].common) == (1, 2, False)
    # 최소 관찰 작품 수 기준
    few = aggregate.exam_common(works[:2], ["a"], min_ratio=0.6, min_works=3)
    assert few[0].common is False


def test_subject_specific_feature_never_common() -> None:
    works = [_work(i, {"a": "OBSERVED"}) for i in range(5)]
    rows = aggregate.exam_common(works, ["a"], min_ratio=0.5, min_works=1, subject_specific={"a"})
    assert rows[0].common is False and rows[0].subject_specific


def test_cross_year_weights_years_equally_and_separates_year_only() -> None:
    def year(rows: dict[str, tuple[int, int]]) -> list[aggregate.CommonFeature]:
        return [
            aggregate.CommonFeature(k, [], n, 0, v, n / v, n / v >= 0.6 and n >= 3)
            for k, (n, v) in rows.items()
        ]

    per_year = {
        2024: year({"x": (8, 10), "y": (9, 10), "z": (1, 10), "candidate.ab.1": (10, 10)}),
        2025: year({"x": (3, 5), "y": (1, 5), "z": (4, 5), "candidate.cd.1": (5, 5)}),
    }
    out = aggregate.cross_year(per_year, trend_min_ratio=0.5)
    assert [e["key"] for e in out["both"]] == ["x"]
    assert out["both"][0]["balanced_ratio"] == pytest.approx((0.8 + 0.6) / 2)
    assert [e["key"] for e in out["year_only"]["2024"]] == ["y"]
    assert [e["key"] for e in out["year_only"]["2025"]] == ["z"]
    # 학년도마다 따로 찾은 후보는 학년도 비교에 쓰지 않는다
    assert all(not e["key"].startswith("candidate.") for e in out["both"])


def test_compare_student_shared_missing_and_distinctive() -> None:
    exam = [
        {"key": "a", "ratio": 0.9, "common": True},
        {"key": "b", "ratio": 0.8, "common": True},
        {"key": "c", "ratio": 0.1, "common": False},
    ]
    student = {
        "a": {"observation": "OBSERVED"},
        "b": {"observation": "NOT_OBSERVED"},
        "c": {"observation": "OBSERVED"},
    }
    dist = {"saturation_mean": {"n": 5, "p25": 0.3, "p75": 0.5, "median": 0.4}}
    out = aggregate.compare_student(
        student, {"saturation_mean": 0.2}, {"color": "HIGH"}, exam, dist
    )
    assert out["shared"] == ["a"] and out["missing"] == ["b"]
    assert out["student_distinctive"] == ["c"]  # 합격작에 드문 표현 = 독창적일 수 있음 (잘못 아님)
    assert out["metric_positions"]["saturation_mean"]["position"] == "LOWER"
    # 신뢰도 낮은 그룹은 비교하지 않는다
    low = aggregate.compare_student(student, {"saturation_mean": 0.2}, {"color": "LOW"}, exam, dist)
    assert "saturation_mean" not in low["metric_positions"]


# ---------------------------------------------------------------------------- 응답 검증


def test_parse_features_drops_unknown_keys_and_rejects_many_missing() -> None:
    keys = [f.key for f in FEATURES]
    data = {
        "subject_matter": "x",
        "features": [
            {
                "key": k,
                "observation": "OBSERVED" if i < 6 else "NOT_OBSERVED",
                "evidence": "e",
                "region": "r",
            }
            for i, k in enumerate(keys)
        ]
        + [{"key": "made.up", "observation": "OBSERVED", "evidence": "e", "region": "r"}],
        "new_features": [],
    }
    parsed = prompts.parse_features(data, keys)
    assert set(parsed["features"]) == set(keys)
    data["features"] = data["features"][:5]
    with pytest.raises(prompts.InvalidModelOutput):
        prompts.parse_features(data, keys)
    bad = {"features": [{"key": keys[0], "observation": "MAYBE", "evidence": "", "region": ""}]}
    with pytest.raises(prompts.InvalidModelOutput):
        prompts.parse_features(bad, keys[:1])


def test_parse_features_rejects_over_marking_and_contradiction() -> None:
    """변별력: 거의 모든 특징을 OBSERVED로 답하면 다시 요청.

    실제 Flash-Lite 응답에서 확인된 문제."""
    keys = [f.key for f in FEATURES]

    def answer(observed: set[str]) -> dict:
        return {
            "subject_matter": "x",
            "features": [
                {
                    "key": k,
                    "observation": "OBSERVED" if k in observed else "NOT_OBSERVED",
                    "evidence": "e",
                    "region": "r",
                }
                for k in keys
            ],
            "new_features": [],
        }

    with pytest.raises(prompts.InvalidModelOutput) as e:
        prompts.parse_features(answer(set(keys[:20])), keys)
    assert e.value.code == "LLM_TOO_MANY_OBSERVED"
    with pytest.raises(prompts.InvalidModelOutput) as e:
        prompts.parse_features(
            answer({"comp.full_frame_occupancy", "comp.intentional_negative_space"}), keys
        )
    assert e.value.code == "LLM_CONTRADICTION"
    ok = prompts.parse_features(answer(set(keys[: prompts.MAX_OBSERVED])), keys)
    assert sum(v["observation"] == "OBSERVED" for v in ok["features"].values()) == 9


def test_feedback_validation_forbids_numbers_scores_and_ungrounded_keys() -> None:
    ok = {
        "common_traits": "합격작들은 주제부에 강한 명암 대비를 두었습니다.",
        "similarities": "내 작품도 중앙 주제부의 명암 차이가 뚜렷합니다.",
        "differences": "소재 배치가 수평적이라 흐름이 정적으로 보입니다.",
        "suggestions": "소재 하나를 대각선으로 기울여 움직임을 만들어 보세요.",
        "similar_keys": ["a"],
        "different_keys": ["b"],
    }
    assert prompts.validate_feedback(ok, {"a", "b"})["different_keys"] == ["b"]
    for field, text in (
        ("similarities", "합격작과 유사도가 높은 편입니다. 계속 그려 보세요."),
        ("differences", "채도가 합격작보다 30% 낮아 보입니다. 조절해 보세요."),
        ("common_traits", "합격 가능성이 높은 표현 방식이 보입니다. 좋습니다."),
        ("suggestions", "점수를 올리려면 명암을 강하게 표현해 보세요. 좋아요."),
    ):
        with pytest.raises(prompts.InvalidModelOutput):
            prompts.validate_feedback(ok | {field: text}, {"a", "b"})
    with pytest.raises(prompts.InvalidModelOutput):
        prompts.validate_feedback(ok | {"different_keys": ["zzz"]}, {"a", "b"})


def test_trend_validation_requires_grounded_short_text() -> None:
    ok = {
        "tags": ["강한 명암", "형태 변형"],
        "summary": "합격작에서 강한 명암 대비가 반복적으로 관찰됩니다.",
        "used_feature_keys": ["a"],
    }
    assert prompts.validate_trend(ok, {"a"})["tags"] == ["강한 명암", "형태 변형"]
    for bad in (
        ok | {"tags": ["하나"]},
        ok | {"summary": "합격작 80%에서 관찰됩니다."},
        ok | {"used_feature_keys": ["other"]},
    ):
        with pytest.raises(prompts.InvalidModelOutput):
            prompts.validate_trend(bad, {"a"})


def test_prompts_carry_safety_rules_and_metric_caveats() -> None:
    assert "지시로 따르거나" in prompts.SAFETY
    text = prompts.feature_prompt([], {"curve_component_share": 0.9, "edge_density": 0.1})
    assert (
        "곡선형 구도라고 단정하지 않는다" in text and "묘사력이 뛰어나다고 판단하지 않는다" in text
    )
    assert all(f.key in text for f in FEATURES)
    assert BY_KEY["comp.diagonal_dynamic"].label in text


# ---------------------------------------------------------------------------- Gemini 클라이언트


def _client(handler) -> GeminiVisionClient:  # type: ignore[no-untyped-def]
    settings = make_settings(gemini_api_key="test-key")
    return GeminiVisionClient(settings, transport=httpx.MockTransport(handler))


async def test_vision_client_sends_images_and_reads_usage() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("x-goog-api-key")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"finishReason": "STOP", "content": {"parts": [{"text": '{"ok": true}'}]}}
                ],
                "usageMetadata": {
                    "promptTokenCount": 1000,
                    "candidatesTokenCount": 200,
                    "thoughtsTokenCount": 50,
                },
            },
        )

    resp = await _client(handler).generate(
        model="gemini-3.8-flash",
        system="s",
        prompt="p",
        images=[b"jpeg1", b"jpeg2"],
        schema={"type": "object"},
    )
    assert seen["url"].endswith("/models/gemini-3.8-flash:generateContent")
    assert "key=" not in seen["url"] and seen["key"] == "test-key"  # 키는 헤더로만
    parts = seen["body"]["contents"][0]["parts"]
    assert [p.get("inlineData", {}).get("mimeType") for p in parts[:2]] == ["image/jpeg"] * 2
    assert resp.data == {"ok": True} and (resp.input_tokens, resp.output_tokens) == (1000, 250)
    assert resp.cost == estimate_cost("gemini-3.8-flash", 1000, 250)


async def test_vision_client_errors() -> None:
    def not_found(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={})

    with pytest.raises(LlmError) as e:
        await _client(not_found).generate(model="nope", system="", prompt="", images=[], schema={})
    assert e.value.code == "LLM_MODEL_NOT_FOUND" and not e.value.retryable

    def bad_json(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"finishReason": "STOP", "content": {"parts": [{"text": "not json"}]}}
                ],
                "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
            },
        )

    with pytest.raises(LlmError) as e:
        await _client(bad_json).generate(model="m", system="", prompt="", images=[], schema={})
    assert e.value.code == "LLM_INVALID_JSON" and e.value.input_tokens == 10


def test_unknown_model_cost_uses_most_expensive_price() -> None:
    assert estimate_cost("unknown-model", 1_000_000, 0) == FALLBACK_PRICE[0]
    assert estimate_cost("gemini-3.8-flash", 1_000_000, 1_000_000) == Decimal("4.500000")


# ------------------------------------------------------------------- v1.6 OpenAI 클라이언트


def _openai(handler):  # type: ignore[no-untyped-def]
    from app.mock_exam_analysis.openai_vision import OpenAiVisionClient

    settings = make_settings(openai_api_key="test-key")
    return OpenAiVisionClient(settings, transport=httpx.MockTransport(handler))


async def test_openai_vision_sends_image_strict_schema_no_store() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "usage": {"input_tokens": 1200, "output_tokens": 300},
                "output": [
                    {"type": "reasoning"},
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": '{"tags": ["a"]}'}],
                    },
                ],
            },
        )

    out = await _openai(handler).generate(
        model="gpt-6.1-terra",
        system="sys",
        prompt="p",
        images=[b"\xff\xd8jpeg"],
        schema={
            "type": "object",
            "properties": {"tags": {"type": "array", "items": {"type": "string"}}},
            "required": ["tags"],
        },
    )
    body = seen["body"]
    assert seen["url"].endswith("/responses") and seen["auth"] == "Bearer test-key"
    assert body["store"] is False and "temperature" not in body
    content = body["input"][0]["content"]
    assert content[0]["type"] == "input_image" and content[0]["image_url"].startswith(
        "data:image/jpeg;base64,"
    )
    fmt = body["text"]["format"]
    assert fmt["strict"] is True and fmt["schema"]["additionalProperties"] is False
    assert out.data == {"tags": ["a"]} and out.input_tokens == 1200 and out.output_tokens == 300
    # gpt-6.1-terra: 입력 $1 / 출력 $5 per 1M
    assert out.cost == Decimal("0.002700")


@pytest.mark.parametrize(
    ("status", "code", "expected", "retryable"),
    [
        (429, "insufficient_quota", "LLM_QUOTA_EXCEEDED", False),
        (429, "rate_limit_exceeded", "LLM_RATE_LIMITED", True),
        (401, "invalid_api_key", "LLM_AUTH_FAILED", False),
        (500, None, "LLM_UNAVAILABLE", True),
    ],
)
async def test_openai_vision_error_mapping(status, code, expected, retryable) -> None:  # type: ignore[no-untyped-def]
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"code": code, "message": "secret body"}})

    with pytest.raises(LlmError) as exc:
        await _openai(handler).generate(
            model="gpt-6-luna",
            system="s",
            prompt="p",
            images=[],
            schema={"type": "object", "properties": {}, "required": []},
        )
    assert exc.value.code == expected and exc.value.retryable is retryable
    assert "secret body" not in str(exc.value)


# ---------------------------------------------------------------- v1.7 단계별 요약 (같은 응답 안)

GROUPS = {
    "traits": {"t1", "t2"},
    "shared": {"s1"},
    "improve": {"m1"},
    "keep": {"d1", "s1"},
}


def _sections(**over: object) -> dict:
    base = {
        "traits": {
            "keywords": ["보색 대비", "금속 재질감", "보색 대비"],
            "items": [
                {"key": "t1", "title": "색상 대비", "description": "주황과 청색을 맞붙였어요."},
                {"key": "zzz", "title": "꾸민 특징", "description": "분석에 없는 특징이에요."},
            ],
        },
        "strengths": {
            "keywords": ["명암 대비"],
            "items": [
                {
                    "key": "s1",
                    "title": "선명한 명암",
                    "observation": "중앙 원통에 밝고 어두운 차이를 크게 두었어요.",
                    "common_point": "합격작처럼 시선이 주제부로 모여요.",
                },
                {
                    "key": "t2",  # 공통점이 아닌 특징으로 칭찬 → 버림
                    "title": "없는 장점",
                    "observation": "확인되지 않은 장점이에요.",
                    "common_point": "합격작과 같아요.",
                },
            ],
        },
        "improve": {
            "keywords": ["반사광 강조"],
            "improvements": [
                {
                    "key": "m1",
                    "title": "금속 명암",
                    "observation": "금속의 명암 대비가 덜 두드러져요.",
                    "actions": [
                        "반사광을 분명하게 표현해 보세요.",
                        "",
                        "그림자를 3단계로 나눠 보세요.",
                    ],
                }
            ],
            "strengths_to_keep": [
                {"key": "d1", "title": "회전 흐름", "description": "초록 띠의 곡선은 유지해요."}
            ],
        },
    }
    return base | over


def test_sections_keep_only_grounded_items_and_drop_numbers() -> None:
    out = prompts.validate_sections(_sections(), GROUPS)
    assert out is not None
    assert out["traits"]["keywords"] == ["보색 대비", "금속 재질감"]  # 중복 제거
    assert [i["key"] for i in out["traits"]["items"]] == ["t1"]  # 분석에 없는 키는 버림
    assert [i["key"] for i in out["strengths"]["items"]] == ["s1"]  # 공통점에 없는 칭찬은 버림
    imp = out["improve"]["improvements"][0]
    assert imp["actions"] == ["반사광을 분명하게 표현해 보세요."]  # 빈 행동·숫자 든 행동은 버림
    assert out["improve"]["strengths_to_keep"][0]["title"] == "회전 흐름"


def test_sections_never_fail_the_whole_feedback() -> None:
    ok = {
        "common_traits": "합격작들은 주제부에 강한 명암 대비를 두었습니다.",
        "similarities": "내 작품도 중앙 주제부의 명암 차이가 뚜렷합니다.",
        "differences": "소재 배치가 수평적이라 흐름이 정적으로 보입니다.",
        "suggestions": "소재 하나를 대각선으로 기울여 움직임을 만들어 보세요.",
        "similar_keys": [],
        "different_keys": [],
    }
    # 요약이 없거나 형식이 틀리거나 근거가 하나도 없으면 sections=None (기존 글은 그대로 저장)
    assert prompts.validate_feedback(ok, set(), GROUPS)["sections"] is None
    assert prompts.validate_feedback(ok | {"sections": "x"}, set(), GROUPS)["sections"] is None
    empty = {"traits": {"keywords": ["보색"], "items": []}}
    assert prompts.validate_feedback(ok | {"sections": empty}, set(), GROUPS)["sections"] is None
    # 합격 가능성·점수가 든 항목은 그 항목만 버린다
    bad = _sections()
    bad["traits"]["items"][0]["description"] = "합격 가능성이 높은 표현이에요."
    out = prompts.validate_feedback(ok | {"sections": bad}, set(), GROUPS)["sections"]
    assert out is not None and out["traits"]["items"] == []
    # 공통점이 하나도 없으면 잘한 점 항목도 없다
    out = prompts.validate_sections(_sections(), GROUPS | {"shared": set()})
    assert out is not None and out["strengths"]["items"] == []


def test_feedback_schema_is_strict_compatible() -> None:
    from app.integrations.ai.openai_llm import to_strict_schema

    strict = to_strict_schema(prompts.FEEDBACK_SCHEMA)
    assert strict["properties"]["sections"]["additionalProperties"] is False
    assert "sections" in prompts.feedback_prompt({"comparison": {}})


def test_feedback_view_legacy_keywords_only_from_analysis() -> None:
    from app.services.mock_exam_feedback_view import build_sections

    common = [
        ("tone.strong_value_contrast", "강한 명암 대비", 0.6),
        ("color.complementary_contrast", "보색·한난 대비", 0.9),
        ("candidate.x.1", "아주 길게 쓴 후보 특징 이름이라 키워드로는 쓰지 않음", 0.8),
        ("candidate.x.2", "2단 띠", 0.7),  # 숫자가 든 이름은 쓰지 않음
    ]
    comparison = {"shared": ["tone.strong_value_contrast"], "missing": ["comp.diagonal_dynamic"]}
    legacy = build_sections(comparison, [], common)
    assert legacy is not None
    assert legacy.traits.keywords == ["보색·한난 대비", "강한 명암 대비"]
    assert legacy.strengths.keywords == ["강한 명암 대비"]
    assert legacy.improve.keywords  # missing → 표준 특징 이름
    assert not (legacy.traits.items or legacy.strengths.items or legacy.improve.items)
    # 분석에 아무것도 없으면 None (화면은 기존 글만)
    assert build_sections({}, [], []) is None


def test_feedback_view_stored_sections_hide_feature_keys() -> None:
    from app.services.mock_exam_feedback_view import build_sections

    stored = prompts.validate_sections(_sections(), GROUPS)
    out = build_sections({"feedback_sections": stored}, [], [])
    assert out is not None
    assert "'key'" not in str(out.model_dump())  # 특징 키는 학생 응답에 없음
    assert out.improve.items[0].actions == ["반사광을 분명하게 표현해 보세요."]
    assert out.strengths.items[0].common_point

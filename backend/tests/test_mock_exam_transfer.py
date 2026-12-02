"""v1.6 분석 결과 선별 이전: 실기고사 tag 재매핑 (DB 없이)."""

from scripts.mock_exam_transfer import remap


def test_remap_candidate_and_discovery_keys_everywhere() -> None:
    tags = {"aaaa1111": "bbbb2222"}
    assert remap("candidate.aaaa1111.3", tags) == "candidate.bbbb2222.3"
    assert remap("discovery.aaaa1111", tags) == "discovery.bbbb2222"
    stats = {
        "per_year": {"2025": {"candidate.aaaa1111.3": 0.7, "color.complementary_contrast": 0.8}},
        "keys": ["candidate.aaaa1111.3", "texture.glossy_reflective"],
    }
    out = remap(stats, tags)
    assert out["per_year"]["2025"] == {
        "candidate.bbbb2222.3": 0.7,
        "color.complementary_contrast": 0.8,
    }
    assert out["keys"] == ["candidate.bbbb2222.3", "texture.glossy_reflective"]
    # 다른 값은 그대로
    assert remap(3, tags) == 3 and remap(None, tags) is None
    assert remap("candidate.cccc3333.1", tags) == "candidate.cccc3333.1"

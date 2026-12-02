"""표준 미술적 특징 분류 (v1.5). 합격작·학생 작품 분석과 집계가 모두 이 키를 쓴다.

- 특징은 '표현 방식'만 다룬다. 출제 소재(예: 감귤·당근)처럼 문제 조건에서 생기는 내용은 특징이
아니다.
- related_metrics: Gemini에게 보조 정보로 함께 보여 주는 OpenCV 지표 (판단의 근거가 아니라 참고).
- 새로 발견한 특징은 Gemini 공통 후보 탐색에서 `candidate.*` 키로 추가된다 (분석 버전별).
- 버전을 바꾸면(키 추가·정의 변경) mock_exam_analysis_version도 바꾼다.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.models.enums import ArtFeatureCategory as C

TAXONOMY_VERSION = "t1"


@dataclass(frozen=True)
class Feature:
    key: str
    category: C
    label: str  # 학생 글·태그에 쓰는 짧은 이름
    definition: str  # 관찰 기준 (Gemini 지시문에 그대로 들어감)
    related_metrics: tuple[str, ...] = ()


FEATURES: tuple[Feature, ...] = (
    Feature(
        "color.high_saturation",
        C.COLOR_USE,
        "선명한 고채도 색",
        "화면의 넓은 부분이 채도가 높은 선명한 색으로 칠해져 있다",
        ("saturation_mean", "high_saturation_share"),
    ),
    Feature(
        "color.dominant_hue_family",
        C.COLOR_SCHEME,
        "주조색 중심 배색",
        "한 색상 계열(예: 노랑·주황)이 화면 전체 색을 이끌고 나머지 색이 보조한다",
        ("hue_entropy_bits", "warm_share"),
    ),
    Feature(
        "color.complementary_contrast",
        C.COLOR_SCHEME,
        "보색·한난 대비",
        "난색과 한색(또는 보색)을 맞붙여 색 대비를 만든다",
        ("warm_share", "cool_share", "palette_contrast_lab"),
    ),
    Feature(
        "color.metallic_neutral_accent",
        C.COLOR_SCHEME,
        "무채색·금속 질감과 유채색 대비",
        "회색·검정·은색의 무채색 부분이 유채색 주제부와 대비를 이룬다",
        ("low_saturation_share", "palette_contrast_lab"),
    ),
    Feature(
        "tone.strong_value_contrast",
        C.COLOR_USE,
        "강한 명암 대비",
        "가장 밝은 부분과 가장 어두운 부분의 차이가 크고 명암 단계가 뚜렷하다",
        ("luminance_std", "tonal_range_p5_p95", "dark_share"),
    ),
    Feature(
        "tone.focal_value_emphasis",
        C.FOCAL_EMPHASIS,
        "주제부 명암 강조",
        "주제부에 가장 강한 명암 대비나 하이라이트를 두어 시선을 모은다",
        ("luminance_std",),
    ),
    Feature(
        "comp.diagonal_dynamic",
        C.DYNAMISM,
        "대각선 중심의 역동적 구도",
        "주요 소재나 형태의 방향이 대각선을 이루어 화면에 움직임을 만든다",
        ("diagonal_share",),
    ),
    Feature(
        "comp.radial_or_spiral_flow",
        C.EYE_FLOW,
        "회전·나선형 흐름",
        "띠·곡선·소재 배치가 회전하거나 소용돌이치는 흐름을 만들어 시선을 이끈다",
        ("curve_component_share",),
    ),
    Feature(
        "comp.central_focal_mass",
        C.COMPOSITION,
        "중앙 주제부 집중",
        "주제부가 화면 중앙 부근에 크게 자리 잡고 주변 소재가 그것을 둘러싼다",
        ("visual_center_offset",),
    ),
    Feature(
        "comp.full_frame_occupancy",
        C.NEGATIVE_SPACE,
        "화면을 가득 채운 구성",
        "소재가 화면 가장자리까지 넓게 차지해 여백이 적다",
        ("content_occupancy",),
    ),
    Feature(
        "comp.intentional_negative_space",
        C.NEGATIVE_SPACE,
        "의도적인 여백 활용",
        "비워 둔 바탕이 소재를 돋보이게 하거나 흐름을 만드는 역할을 한다",
        ("content_occupancy",),
    ),
    Feature(
        "comp.cropped_by_frame",
        C.COMPOSITION,
        "화면 밖으로 잘린 대담한 배치",
        "큰 소재가 화면 가장자리에서 잘려 화면 밖으로 이어지는 듯 배치된다",
        (),
    ),
    Feature(
        "place.overlap_layering",
        C.PLACEMENT,
        "소재 중첩·층 쌓기",
        "소재들이 앞뒤로 겹쳐 여러 층의 깊이를 만든다",
        (),
    ),
    Feature(
        "place.scale_contrast",
        C.PLACEMENT,
        "크기 대비",
        "크게 확대한 소재와 작게 그린 소재를 함께 두어 크기 차이를 강조한다",
        (),
    ),
    Feature(
        "transform.cut_or_cross_section",
        C.TRANSFORMATION,
        "절단·단면 표현",
        "소재를 자르거나 쪼개 단면·속을 드러낸다",
        (),
    ),
    Feature(
        "transform.exaggeration_distortion",
        C.TRANSFORMATION,
        "형태 과장·변형",
        "소재의 형태를 늘리거나 휘거나 과장해 원래 모습과 다르게 표현한다",
        (),
    ),
    Feature(
        "transform.ribbon_peel_strips",
        C.TRANSFORMATION,
        "껍질·띠 형태의 전개",
        "소재의 껍질이나 일부를 길게 풀어낸 띠 형태로 화면을 가로지르게 한다",
        ("curve_component_share",),
    ),
    Feature(
        "relation.interaction_action",
        C.RELATION,
        "소재 간 작용·상호관계",
        "도구가 소재를 자르거나 누르거나 꿰뚫는 등 소재끼리 서로 작용하는 장면을 만든다",
        (),
    ),
    Feature(
        "space.strong_perspective",
        C.SPACE_VOLUME,
        "강한 원근·투시",
        "소재가 앞으로 튀어나오거나 깊이 들어가는 강한 원근(투시) 효과가 있다",
        (),
    ),
    Feature(
        "space.volume_modeling",
        C.SPACE_VOLUME,
        "입체감 있는 양감 표현",
        "명암 단계로 소재의 둥근 양감과 덩어리감이 분명하게 표현된다",
        ("luminance_std",),
    ),
    Feature(
        "texture.glossy_reflective",
        C.MATERIAL_TEXTURE,
        "광택·반사 재질 표현",
        "금속·유리·플라스틱 등의 광택과 반사(하이라이트, 비친 형상)를 표현한다",
        ("bright_share",),
    ),
    Feature(
        "texture.organic_surface",
        C.MATERIAL_TEXTURE,
        "유기적 표면 질감",
        "과일·채소 등 자연물 표면의 결·점·섬유 같은 질감을 묘사한다",
        ("edge_density", "lbp_entropy_bits"),
    ),
    Feature(
        "texture.liquid_splash",
        C.TECHNIQUE,
        "액체·물방울·튀김 효과",
        "즙·물이 튀거나 흐르는 효과, 물방울로 움직임과 생동감을 더한다",
        (),
    ),
    Feature(
        "detail.focal_detail_contrast",
        C.DETAIL,
        "주제부 정밀 묘사와 주변 생략",
        "주제부는 세밀하게, 주변부는 단순하게 묘사해 묘사 밀도에 차이를 둔다",
        ("edge_density",),
    ),
    Feature(
        "detail.crisp_edges",
        C.DETAIL,
        "선명한 외곽과 깔끔한 마감",
        "형태의 외곽선과 색면 경계가 선명하고 마감이 깔끔하다",
        ("edge_density",),
    ),
)

BY_KEY: dict[str, Feature] = {f.key: f for f in FEATURES}


def taxonomy_prompt(extra: list[dict[str, str]] | None = None) -> str:
    """Gemini 지시문용 특징 목록 (키: 기준)."""
    lines = [f"- {f.key} ({f.label}): {f.definition}" for f in FEATURES]
    for c in extra or []:
        lines.append(f"- {c['key']} ({c['label']}): {c['definition']}")
    return "\n".join(lines)

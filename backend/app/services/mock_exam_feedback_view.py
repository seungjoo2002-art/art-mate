"""합격작 비교 피드백 → 학생 화면용 단계별 요약 (v1.7). AI를 호출하지 않는다.

- 새 결과: 내부 분석 comparison 안 `feedback_sections`(같은 비교 응답에서 받아 검증한 요약)를
  그대로 쓴다.
- 기존 결과(요약 없음): 항목은 만들지 않고(빈 배열 → 화면은 기존 글), 키워드만 이미 저장된
  분석 결과의 특징 이름으로 붙인다 — 1단계 합격작 공통 특징, 2단계 공통점(shared),
  3단계 피드백이 다룬 차이 (improvement_keys, 없으면 missing). 근거 없는 키워드는 만들지 않는다.
- 학생 응답에는 특징 키·비율·수치를 넣지 않는다 (이름만).
"""

from __future__ import annotations

from typing import Any

from app.mock_exam_analysis.prompts import FORBIDDEN_STUDENT, KEYWORD_MAX_CHARS
from app.mock_exam_analysis.taxonomy import BY_KEY
from app.schemas.mock_exams import (
    FeedbackImproveStep,
    FeedbackPoint,
    FeedbackSections,
    FeedbackStep,
)

FEEDBACK_SECTIONS_KEY = "feedback_sections"
LEGACY_KEYWORDS = 3


def _points(items: Any) -> list[FeedbackPoint]:
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict) or not it.get("title"):
            continue
        out.append(
            FeedbackPoint(
                title=str(it["title"]),
                description=it.get("description"),
                observation=it.get("observation"),
                common_point=it.get("common_point"),
                actions=[str(a) for a in it.get("actions") or []],
            )
        )
    return out


def _words(values: Any) -> list[str]:
    return [str(v) for v in values if v][:4] if isinstance(values, list) else []


def stored_sections(comparison: dict[str, Any] | None) -> FeedbackSections | None:
    """새 결과의 저장된 요약 → 응답 (특징 키는 버린다)."""
    data = (comparison or {}).get(FEEDBACK_SECTIONS_KEY)
    if not isinstance(data, dict):
        return None
    traits, strengths, improve = (data.get(k) or {} for k in ("traits", "strengths", "improve"))
    return FeedbackSections(
        traits=FeedbackStep(
            keywords=_words(traits.get("keywords")), items=_points(traits.get("items"))
        ),
        strengths=FeedbackStep(
            keywords=_words(strengths.get("keywords")), items=_points(strengths.get("items"))
        ),
        improve=FeedbackImproveStep(
            keywords=_words(improve.get("keywords")),
            items=_points(improve.get("improvements")),
            strengths_to_keep=_points(improve.get("strengths_to_keep")),
        ),
    )


def _label(key: str, labels: dict[str, str]) -> str | None:
    name = labels.get(key) or (BY_KEY[key].label if key in BY_KEY else None)
    if not name or len(name) > KEYWORD_MAX_CHARS or FORBIDDEN_STUDENT.search(name):
        return None  # 긴 후보 이름·숫자가 든 이름은 키워드로 쓰지 않는다
    return name


def _names(keys: list[str], labels: dict[str, str]) -> list[str]:
    out: list[str] = []
    for k in keys:
        name = _label(k, labels)
        if name and name not in out:
            out.append(name)
        if len(out) == LEGACY_KEYWORDS:
            break
    return out


def legacy_sections(
    comparison: dict[str, Any] | None,
    improvement_keys: list[str],
    common: list[tuple[str, str, float]],
) -> FeedbackSections | None:
    """기존 결과: 키워드만 (분석에 있던 특징 이름). common = [(키, 이름, 비율)] 합격작 공통 특징."""
    labels = {k: name for k, name, _ in common}
    ranked = [k for k, _, _ in sorted(common, key=lambda c: -c[2])]
    comp = comparison or {}
    shared = [str(k) for k in comp.get("shared") or []]
    differ = [str(k) for k in improvement_keys] or [str(k) for k in comp.get("missing") or []]
    sections = FeedbackSections(
        traits=FeedbackStep(keywords=_names(ranked, labels)),
        strengths=FeedbackStep(keywords=_names(shared, labels)),
        improve=FeedbackImproveStep(keywords=_names(differ, labels)),
    )
    if not (sections.traits.keywords or sections.strengths.keywords or sections.improve.keywords):
        return None
    return sections


def build_sections(
    comparison: dict[str, Any] | None,
    improvement_keys: list[str],
    common: list[tuple[str, str, float]],
) -> FeedbackSections | None:
    sections = stored_sections(comparison)
    if sections is not None:
        # 요약 키워드가 비었으면 그 단계만 분석 특징 이름으로 채운다
        legacy = legacy_sections(comparison, improvement_keys, common)
        if legacy is not None:
            for name in ("traits", "strengths", "improve"):
                step = getattr(sections, name)
                if not step.keywords:
                    step.keywords = getattr(legacy, name).keywords
        return sections
    return legacy_sections(comparison, improvement_keys, common)

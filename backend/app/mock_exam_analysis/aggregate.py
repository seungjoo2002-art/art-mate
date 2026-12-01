"""자체 통계: 실기고사별 공통 특징, 두 학년도 공통 경향, 학생 비교 (순수 함수 — DB·외부 호출 없음).

등장 빈도는 작품별 관찰 결과(OBSERVED 행)를 Python이 센다. Gemini가 센 숫자는 쓰지 않는다.
기준값(min_ratio 등)은 설정의 '초기값'이며 검증된 합격 기준이 아니다.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any

from app.mock_exam_analysis.metrics import KEY_METRICS

OBS = "OBSERVED"
NOT = "NOT_OBSERVED"
UNC = "UNCERTAIN"


@dataclass
class WorkAnalysis:
    """합격작 1장의 분석 결과 (집계 입력)."""

    work_id: str
    features: dict[str, dict[str, str]]  # key → {observation, evidence, region}
    key_values: dict[str, float]
    reliability: dict[str, str]


@dataclass
class CommonFeature:
    key: str
    observed_ids: list[str]
    observed: int
    uncertain: int
    valid: int  # 유효 분석 작품 수 (분모)
    ratio: float
    common: bool
    evidence: list[str] = field(default_factory=list)
    subject_specific: bool = False


def _round(x: float) -> float:
    return round(float(x), 4)


def distribution(values: list[float]) -> dict[str, float] | None:
    if not values:
        return None
    s = sorted(values)
    q = statistics.quantiles(s, n=4, method="inclusive") if len(s) >= 2 else [s[0]] * 3
    return {
        "n": len(s),
        "mean": _round(statistics.fmean(s)),
        "median": _round(statistics.median(s)),
        "p25": _round(q[0]),
        "p75": _round(q[2]),
        "min": _round(s[0]),
        "max": _round(s[-1]),
    }


def metric_distributions(works: list[WorkAnalysis]) -> dict[str, dict[str, float] | None]:
    """대표 지표 분포. 그 지표 그룹의 신뢰도가 LOW인 작품은 뺀다."""
    out: dict[str, dict[str, float] | None] = {}
    for name, (group, _) in KEY_METRICS.items():
        vals = [
            w.key_values[name]
            for w in works
            if name in w.key_values and w.reliability.get(group) != "LOW"
        ]
        out[name] = distribution(vals)
    return out


def exam_common(
    works: list[WorkAnalysis],
    keys: list[str],
    *,
    min_ratio: float,
    min_works: int,
    subject_specific: set[str] | None = None,
) -> list[CommonFeature]:
    """특징별 관찰 작품 수·비율·공통 여부. 비율 분모 = 유효 분석 작품 수 (UNCERTAIN도 분모에 포함:
    '관찰되지 않음'과 구분은 하지만 관찰로 세지 않는다 → 보수적)."""
    valid = len(works)
    out = []
    for key in keys:
        observed_ids = [
            w.work_id for w in works if w.features.get(key, {}).get("observation") == OBS
        ]
        uncertain = sum(1 for w in works if w.features.get(key, {}).get("observation") == UNC)
        n = len(observed_ids)
        ratio = n / valid if valid else 0.0
        specific = key in (subject_specific or set())
        out.append(
            CommonFeature(
                key=key,
                observed_ids=observed_ids,
                observed=n,
                uncertain=uncertain,
                valid=valid,
                ratio=_round(ratio),
                common=(not specific) and n >= min_works and ratio >= min_ratio,
                evidence=[
                    w.features[key]["evidence"]
                    for w in works
                    if w.features.get(key, {}).get("observation") == OBS
                    and w.features[key].get("evidence")
                ][:5],
                subject_specific=specific,
            )
        )
    out.sort(key=lambda f: (-f.ratio, f.key))
    return out


def cross_year(
    per_year: dict[int, list[CommonFeature]], *, trend_min_ratio: float
) -> dict[str, Any]:
    """두 학년도(이상) 비교. 학년도마다 같은 비중으로 본다 (합격작이 많은 해가 지배하지 않게).

    - both: 모든 학년도에서 비율 ≥ trend_min_ratio 이고, 적어도 한 학년도에서 공통 특징(common)
    - year_only[y]: 그 학년도에서만 공통 특징이고 다른 학년도에서는 trend_min_ratio 미만
    - candidate.* (학년도마다 따로 찾은 후보)는 학년도 사이에 같은 특징인지 알 수 없어 비교에서 뺀다
    """
    years = sorted(per_year)
    tables = {
        y: {f.key: f for f in per_year[y] if not f.key.startswith("candidate.")} for y in years
    }
    keys = set.intersection(*(set(t) for t in tables.values())) if tables else set()
    both, year_only = [], {y: [] for y in years}
    for key in sorted(keys):
        rows = [tables[y][key] for y in years]
        if any(r.subject_specific for r in rows):
            continue
        balanced = statistics.fmean(r.ratio for r in rows)
        entry = {
            "key": key,
            "balanced_ratio": _round(balanced),
            "by_year": {
                str(y): {
                    "ratio": tables[y][key].ratio,
                    "observed": tables[y][key].observed,
                    "valid": tables[y][key].valid,
                }
                for y in years
            },
        }
        if all(r.ratio >= trend_min_ratio for r in rows) and any(r.common for r in rows):
            both.append(entry)
        else:
            for y in years:
                others = [tables[o][key] for o in years if o != y]
                if tables[y][key].common and all(o.ratio < trend_min_ratio for o in others):
                    year_only[y].append(entry)
    both.sort(key=lambda e: -e["balanced_ratio"])
    return {"years": years, "both": both, "year_only": {str(y): v for y, v in year_only.items()}}


def metric_trend(per_year: dict[int, dict[str, dict[str, float] | None]]) -> dict[str, Any]:
    """지표별 학년도 중앙값과 사분위 범위 겹침 (두 해만으로 증가·감소 추세를 말하지 않는다)."""
    out: dict[str, Any] = {}
    for name in KEY_METRICS:
        rows = {y: d.get(name) for y, d in per_year.items()}
        if any(r is None for r in rows.values()):
            continue
        ranges = [(r["p25"], r["p75"]) for r in rows.values() if r]
        overlap = max(lo for lo, _ in ranges) <= min(hi for _, hi in ranges)
        out[name] = {
            "median_by_year": {str(y): r["median"] for y, r in rows.items() if r},
            "iqr_overlap": overlap,
        }
    return out


# ---------------------------------------------------------------------------- 학생 비교


def position(value: float, dist: dict[str, float] | None) -> str | None:
    """합격작 분포 대비 위치 (말로만 쓰는 내부 값). 범위 안이 '좋다'는 뜻이 아니다."""
    if not dist or dist.get("n", 0) < 3:
        return None
    if value < dist["p25"]:
        return "LOWER"
    if value > dist["p75"]:
        return "HIGHER"
    return "WITHIN"


def compare_student(
    student: dict[str, dict[str, str]],
    student_values: dict[str, float],
    student_reliability: dict[str, str],
    exam_features: list[dict[str, Any]],
    exam_metrics: dict[str, dict[str, float] | None],
) -> dict[str, Any]:
    """학생 작품 vs 같은 실기고사 공통 특징. exam_features: [{key, ratio, common, label, ...}]."""
    common = [f for f in exam_features if f["common"]]
    common_keys = {f["key"] for f in common}
    rare = {f["key"] for f in exam_features if f["ratio"] < 0.34}
    shared, missing, unclear = [], [], []
    for f in common:
        obs = student.get(f["key"], {}).get("observation", UNC)
        target = shared if obs == OBS else missing if obs == NOT else unclear
        target.append(f["key"])
    distinctive = [
        k
        for k, v in student.items()
        if v.get("observation") == OBS and k not in common_keys and k in rare
    ]
    metrics = {}
    for name, (group, label) in KEY_METRICS.items():
        if student_reliability.get(group) == "LOW" or name not in student_values:
            continue
        pos = position(student_values[name], exam_metrics.get(name))
        if pos:
            metrics[name] = {"label": label, "position": pos}
    return {
        "shared": shared,
        "missing": missing,
        "unclear": unclear,
        "student_distinctive": distinctive,
        "metric_positions": metrics,
    }

"""OpenCV 정량 지표 (내부 전용 — 학생에게 보여 주지 않고 점수로 쓰지 않는다).

지표는 Gemini의 미술적 해석을 보조하고 작품 사이 표현 차이를 비교하는 데만 쓴다.
정의·단위·한계: docs/mock-exam-analysis-v1.5.md §4. 모든 값은 0~1로 정규화하거나 단위를 이름에
적는다.

해석 주의 (코드에서도 이 방향으로만 쓴다)
- 곡선 성분이 많다 ≠ 곡선형 구도. 경계선 밀도가 높다 ≠ 묘사력이 뛰어나다.
- 점유율·여백은 종이 영역을 찾았을 때만 의미가 있다 (reliability.composition).
- 촬영 노출·화이트밸런스에 민감한 값(절대 명도·채도)은 reliability.tone으로 표시한다.
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np

METRICS_VERSION = "m1"
HUE_BINS = 12  # 30도 간격
GRID = 3


def _r(x: float, n: int = 4) -> float:
    return round(float(x), n)


def _entropy(hist: np.ndarray) -> float:
    p = hist.astype(np.float64)
    total = p.sum()
    if total <= 0:
        return 0.0
    p = p[p > 0] / total
    return float(-(p * np.log2(p)).sum())


def _grid(values: np.ndarray, fn) -> list[list[float]]:  # type: ignore[no-untyped-def]
    h, w = values.shape[:2]
    out = []
    for i in range(GRID):
        row = []
        for j in range(GRID):
            cell = values[i * h // GRID : (i + 1) * h // GRID, j * w // GRID : (j + 1) * w // GRID]
            row.append(_r(fn(cell)))
        out.append(row)
    return out


def color_metrics(rgb: np.ndarray) -> dict[str, Any]:
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV_FULL).astype(np.float32)
    hue = hsv[..., 0] * (360.0 / 256.0)
    sat = hsv[..., 1] / 255.0
    val = hsv[..., 2] / 255.0
    chroma = (sat > 0.2) & (val > 0.15)  # 유채색으로 볼 픽셀
    chroma_share = float(chroma.mean())
    hist, _ = np.histogram(hue[chroma], bins=HUE_BINS, range=(0, 360), weights=sat[chroma])
    hist_norm = hist / hist.sum() if hist.sum() > 0 else hist
    # 난색(0~60, 300~360도) vs 한색(150~270도) — 유채색 픽셀만
    h = hue[chroma]
    warm = float(((h < 60) | (h >= 300)).mean()) if h.size else 0.0
    cool = float(((h >= 150) & (h < 270)).mean()) if h.size else 0.0

    # 주요 색 (Lab k-means, 다운샘플)
    small = cv2.resize(
        rgb, (160, int(160 * rgb.shape[0] / rgb.shape[1])), interpolation=cv2.INTER_AREA
    )
    lab = cv2.cvtColor(small, cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float32)
    k = 6
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5)
    cv2.setRNGSeed(7)  # 재현성
    _, labels, centers = cv2.kmeans(lab, k, None, criteria, 3, cv2.KMEANS_PP_CENTERS)
    shares = np.bincount(labels.ravel(), minlength=k) / labels.size
    order = np.argsort(-shares)
    centers_rgb = cv2.cvtColor(centers.reshape(1, k, 3).astype(np.uint8), cv2.COLOR_LAB2RGB)[0]
    dominant = [{"rgb": [int(c) for c in centers_rgb[i]], "share": _r(shares[i])} for i in order]
    # 색상 대비: 주요 색 쌍의 Lab 거리 (점유율 가중 평균)
    dist, wsum = 0.0, 0.0
    for a in range(k):
        for b in range(a + 1, k):
            weight = shares[a] * shares[b]
            dist += weight * float(np.linalg.norm(centers[a] - centers[b]))
            wsum += weight

    # Hasler–Süsstrunk colorfulness (영역별)
    def colorfulness(cell: np.ndarray) -> float:
        c = cell.astype(np.float32)
        rg = c[..., 0] - c[..., 1]
        yb = 0.5 * (c[..., 0] + c[..., 1]) - c[..., 2]
        return (
            np.sqrt(rg.std() ** 2 + yb.std() ** 2) + 0.3 * np.sqrt(rg.mean() ** 2 + yb.mean() ** 2)
        ) / 100

    return {
        "hue_histogram": [_r(x) for x in hist_norm],
        "hue_entropy_bits": _r(_entropy(hist)),
        "chromatic_share": _r(chroma_share),
        "saturation_mean": _r(sat.mean()),
        "saturation_std": _r(sat.std()),
        "high_saturation_share": _r((sat > 0.6).mean()),
        "low_saturation_share": _r((sat < 0.15).mean()),
        "warm_share": _r(warm),
        "cool_share": _r(cool),
        "dominant_colors": dominant,
        "palette_contrast_lab": _r(dist / wsum if wsum else 0.0, 2),
        "colorfulness_grid": _grid(rgb, colorfulness),
        "colorfulness": _r(colorfulness(rgb)),
    }


def tone_metrics(rgb: np.ndarray) -> dict[str, Any]:
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    lum = lab[..., 0].astype(np.float32) / 255.0
    p5, p95 = np.percentile(lum, [5, 95])
    hist, _ = np.histogram(lum, bins=8, range=(0, 1))
    return {
        "luminance_mean": _r(lum.mean()),
        "luminance_std": _r(lum.std()),
        "tonal_range_p5_p95": _r(p95 - p5),
        "bright_share": _r((lum > 0.8).mean()),
        "dark_share": _r((lum < 0.2).mean()),
        "luminance_histogram": [_r(x) for x in hist / hist.sum()],
        "luminance_grid": _grid(lum, lambda c: c.mean()),
        "local_contrast_grid": _grid(lum, lambda c: c.std()),
    }


def _weight_map(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """시각적 무게 근사: 종이색(테두리 중앙값)과의 Lab 거리. (무게, 내용 마스크)"""
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    border = np.concatenate(
        [
            lab[:4].reshape(-1, 3),
            lab[-4:].reshape(-1, 3),
            lab[:, :4].reshape(-1, 3),
            lab[:, -4:].reshape(-1, 3),
        ]
    )
    paper = np.median(border, axis=0)
    diff = np.linalg.norm(lab - paper, axis=2)
    weight = np.clip(diff / 100.0, 0, 1)
    return weight, diff > 18


def composition_metrics(rgb: np.ndarray, gray: np.ndarray, edges: np.ndarray) -> dict[str, Any]:
    h, w = gray.shape
    weight, content = _weight_map(rgb)
    total = weight.sum() or 1.0
    ys, xs = np.mgrid[0:h, 0:w]
    cx = float((weight * xs).sum() / total) / w
    cy = float((weight * ys).sum() / total) / h
    density = _grid(weight, lambda c: c.mean())

    # 직선 방향 (확률적 허프 변환)
    lines = cv2.HoughLinesP(
        edges, 1, np.pi / 180, threshold=60, minLineLength=max(h, w) // 25, maxLineGap=6
    )
    bins = {"horizontal": 0.0, "vertical": 0.0, "diagonal": 0.0}
    straight_len = 0.0
    if lines is not None:
        for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4):  # OpenCV 4·5 출력 모양 차이
            length = float(np.hypot(x2 - x1, y2 - y1))
            angle = abs(np.degrees(np.arctan2(y2 - y1, x2 - x1))) % 180
            straight_len += length
            if angle < 15 or angle > 165:
                bins["horizontal"] += length
            elif 75 < angle < 105:
                bins["vertical"] += length
            else:
                bins["diagonal"] += length
    line_total = sum(bins.values()) or 1.0
    edge_px = float(edges.sum() / 255) or 1.0
    # 곡선 성분 근사: 직선으로 설명되지 않는 경계선 비율 (곡선형 '구도'를 뜻하지 않음)
    curve_share = max(0.0, 1.0 - straight_len / edge_px)

    # 대칭성 (1 = 완전 대칭)
    g = gray.astype(np.float32) / 255.0
    lr = 1.0 - float(np.abs(g - g[:, ::-1]).mean()) * 2
    tb = 1.0 - float(np.abs(g - g[::-1, :]).mean()) * 2
    return {
        "content_occupancy": _r(content.mean()),
        "margin_share": _r(1 - content.mean()),
        "visual_center": {"x": _r(cx), "y": _r(cy)},
        "visual_center_offset": _r(np.hypot(cx - 0.5, cy - 0.5)),
        "density_grid": density,
        "line_direction_share": {k: _r(v / line_total) for k, v in bins.items()},
        "diagonal_share": _r(bins["diagonal"] / line_total),
        "curve_component_share": _r(min(curve_share, 1.0)),
        "symmetry_lr": _r(max(lr, 0.0)),
        "symmetry_tb": _r(max(tb, 0.0)),
    }


def _glcm(gray: np.ndarray, levels: int = 16) -> dict[str, float]:
    """수평·수직 1픽셀 거리 GLCM (NumPy 구현, 대칭·정규화)."""
    q = (gray.astype(np.int32) * levels // 256).clip(0, levels - 1)
    mats = []
    for a, b in ((q[:, :-1], q[:, 1:]), (q[:-1, :], q[1:, :])):
        m = np.zeros((levels, levels), np.float64)
        np.add.at(m, (a.ravel(), b.ravel()), 1)
        m = m + m.T
        mats.append(m / m.sum())
    p = sum(mats) / 2
    i, j = np.mgrid[0:levels, 0:levels]
    return {
        "glcm_contrast": _r((p * (i - j) ** 2).sum(), 3),
        "glcm_homogeneity": _r((p / (1 + np.abs(i - j))).sum()),
        "glcm_energy": _r(np.sqrt((p**2).sum())),
    }


def _lbp_entropy(gray: np.ndarray) -> float:
    """8-이웃 LBP 코드 분포의 엔트로피 (질감 다양성)."""
    g = gray.astype(np.int16)
    c = g[1:-1, 1:-1]
    code = np.zeros_like(c, dtype=np.uint8)
    offsets = [(-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1)]
    for bit, (dy, dx) in enumerate(offsets):
        n = g[1 + dy : g.shape[0] - 1 + dy, 1 + dx : g.shape[1] - 1 + dx]
        code |= (n >= c).astype(np.uint8) << bit
    hist = np.bincount(code.ravel(), minlength=256)
    return _entropy(hist)


def texture_metrics(gray: np.ndarray, edges: np.ndarray) -> dict[str, Any]:
    def gray_entropy(cell: np.ndarray) -> float:
        return _entropy(np.bincount(cell.ravel() // 8, minlength=32)) / 5.0  # 0~1

    small = cv2.resize(
        gray, (512, int(512 * gray.shape[0] / gray.shape[1])), interpolation=cv2.INTER_AREA
    )
    return {
        "edge_density": _r((edges > 0).mean()),
        "edge_density_grid": _grid(edges > 0, lambda c: c.mean()),
        "spatial_entropy_grid": _grid(gray, gray_entropy),
        "lbp_entropy_bits": _r(_lbp_entropy(small)),
        **_glcm(small),
    }


def extract(rgb: np.ndarray, quality: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(지표, 신뢰도). 신뢰도: 그룹별 HIGH/MEDIUM/LOW + 사유."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    v = float(np.median(blurred))
    edges = cv2.Canny(blurred, int(max(0, 0.66 * v)), int(min(255, 1.33 * v + 30)))
    metrics = {
        "version": METRICS_VERSION,
        "size": [int(rgb.shape[1]), int(rgb.shape[0])],
        "color": color_metrics(rgb),
        "tone": tone_metrics(rgb),
        "composition": composition_metrics(rgb, gray, edges),
        "texture": texture_metrics(gray, edges),
    }
    flags = set(quality.get("flags", []))
    paper = quality.get("paper")

    def level(bad: bool, warn: bool) -> str:
        return "LOW" if bad else ("MEDIUM" if warn else "HIGH")

    reliability = {
        "color": level("TOO_DARK" in flags or "TOO_BRIGHT" in flags, "COLOR_CAST" in flags),
        "tone": level("TOO_DARK" in flags or "TOO_BRIGHT" in flags, False),
        # 점유율·여백·무게중심은 종이 경계를 알아야 의미가 있다
        "composition": level(paper == "UNCERTAIN", paper == "FULL_FRAME"),
        "texture": level("BLURRY" in flags, quality.get("sharpness", 999) < 150),
        "notes": sorted(flags) + ([f"paper:{paper}"] if paper else []),
    }
    return metrics, reliability


# 학생 비교·Gemini 보조 정보에 쓰는 대표 스칼라 지표 (재현성이 비교적 높은 것만)
KEY_METRICS: dict[str, tuple[str, str]] = {
    "saturation_mean": ("color", "평균 채도"),
    "low_saturation_share": ("color", "저채도(무채색) 영역 비율"),
    "high_saturation_share": ("color", "고채도 영역 비율"),
    "hue_entropy_bits": ("color", "색상 다양성(엔트로피)"),
    "warm_share": ("color", "난색 비율"),
    "cool_share": ("color", "한색 비율"),
    "palette_contrast_lab": ("color", "주요 색 사이 대비"),
    "luminance_std": ("tone", "명도 분산(명암 대비)"),
    "tonal_range_p5_p95": ("tone", "명도 범위"),
    "dark_share": ("tone", "어두운 영역 비율"),
    "bright_share": ("tone", "밝은 영역 비율"),
    "content_occupancy": ("composition", "화면 점유율"),
    "visual_center_offset": ("composition", "무게중심 치우침"),
    "diagonal_share": ("composition", "대각선 성분"),
    "curve_component_share": ("composition", "곡선 성분"),
    "edge_density": ("texture", "경계선 밀도"),
    "lbp_entropy_bits": ("texture", "질감 다양성"),
}


def key_values(metrics: dict[str, Any]) -> dict[str, float]:
    return {name: float(metrics[group][name]) for name, (group, _) in KEY_METRICS.items()}

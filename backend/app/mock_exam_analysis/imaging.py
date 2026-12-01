"""이미지 검사·전처리 (합격작과 학생 작품에 같은 과정을 쓴다).

원칙
- 원본 파일은 읽기만 한다. 분석용 사본만 만든다 (EXIF 방향 보정 → RGB → 작품 영역 → 크기 정규화).
- 색·명암 보정(화이트밸런스·대비 늘리기)을 하지 않는다. 작품 고유의 색채·명암을 바꾸지 않기
위해서다.
  촬영 환경 차이(색 치우침·노출)는 값으로 기록만 하고 지표 신뢰도에 반영한다.
- 작품(종이) 영역 검출이 확실할 때만 원근 보정한다. 불확실하면 원본 구도를 그대로 쓰고
  '구성' 지표(점유율·여백·무게중심)의 신뢰도를 낮춘다.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_PIXELS = 60_000_000  # 압축 폭탄 방지
MIN_SIDE = 400  # 이보다 작으면 분석하지 않음
BLUR_LOW = 60.0  # 라플라시안 분산 (분석 크기 기준) 이하면 흐림 의심
DARK_MEAN, BRIGHT_MEAN = 0.18, 0.92  # 평균 명도(0~1) 범위 밖이면 노출 문제
CLIP_RATIO = 0.25  # 완전 흰색/검정 픽셀 비율이 이 이상이면 노출 과다/부족 의심
CAST_LIMIT = 0.12  # 회색 세계 가정 색 치우침 (정보용)


class ImageInvalid(ValueError):
    """열 수 없거나 분석할 수 없는 이미지 (코드는 사용자·로그용 안전한 값)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class Prepared:
    """분석용 이미지와 품질 기록. rgb는 uint8 HxWx3 (분석 크기)."""

    rgb: np.ndarray
    sha256: str
    dhash: str
    original_size: tuple[int, int]
    quality: dict[str, Any] = field(default_factory=dict)
    usable: bool = True
    paper_detected: bool = False

    def jpeg(self, quality: int = 90) -> bytes:
        buf = io.BytesIO()
        Image.fromarray(self.rgb).save(buf, format="JPEG", quality=quality, optimize=True)
        return buf.getvalue()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_rgb(data: bytes) -> tuple[np.ndarray, tuple[int, int]]:
    """바이트 → RGB 배열. EXIF 방향 보정, 투명 영역은 흰 바탕으로 합성 (스캔·캡처 PNG)."""
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            size = img.size
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                rgba = img.convert("RGBA")
                base = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                img = Image.alpha_composite(base, rgba)
            rgb = np.asarray(img.convert("RGB"), dtype=np.uint8)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError):
        raise ImageInvalid("IMAGE_UNREADABLE", "The image could not be opened") from None
    if min(rgb.shape[:2]) < MIN_SIDE:
        raise ImageInvalid("IMAGE_TOO_SMALL", f"The image is smaller than {MIN_SIDE}px")
    return rgb, size


def resize_max(rgb: np.ndarray, max_side: int) -> np.ndarray:
    h, w = rgb.shape[:2]
    scale = max_side / max(h, w)
    if scale >= 1:
        return rgb
    return cv2.resize(rgb, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)


def dhash(rgb: np.ndarray, size: int = 16) -> str:
    """차이 해시 (256비트, 16진수 64자 → 앞 32자 저장). 같은 그림의 재캡처·크기 변경을 잡는다."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    small = cv2.resize(gray, (size + 1, size), interpolation=cv2.INTER_AREA)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return f"{value:0{size * size // 4}x}"[:32]


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def near_duplicate(a: str, b: str, threshold: int = 12) -> bool:
    """dHash 128비트(32자) 기준 해밍 거리. 12 이하 = 거의 같은 그림 (크롭·압축 차이)."""
    return hamming(a, b) <= threshold


def _order_quad(pts: np.ndarray) -> np.ndarray:
    pts = pts.reshape(4, 2).astype(np.float32)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array(
        [pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]],
        dtype=np.float32,
    )


def _quad_from_contour(contour: np.ndarray) -> np.ndarray | None:
    hull = cv2.convexHull(contour)
    peri = cv2.arcLength(hull, True)
    for eps in (0.01, 0.02, 0.03, 0.05, 0.08):
        approx = cv2.approxPolyDP(hull, eps * peri, True)
        if len(approx) == 4:
            return approx
    return None


def _plain_background(gray: np.ndarray, quad: np.ndarray) -> bool:
    """사각형 바깥이 '배경'처럼 보이는지: 충분히 넓고, 경계선이 적고, 안쪽과 밝기가 다르다.
    (작품 안의 큰 색면을 종이로 잘못 보고 원근 보정해 작품을 망가뜨리지 않기 위한 검사)"""
    mask = np.zeros(gray.shape, np.uint8)
    cv2.fillConvexPoly(mask, quad.astype(np.int32), 255)
    outside = mask == 0
    if outside.mean() < 0.04:
        return False
    edges = cv2.Canny(gray, 40, 120) > 0
    out_edge = float(edges[outside].mean())
    diff = abs(float(gray[outside].mean()) - float(gray[~outside].mean()))
    return out_edge < 0.06 and diff > 25


def find_paper(rgb: np.ndarray) -> tuple[np.ndarray | None, str]:
    """종이(작품) 사각형 검출. (꼭짓점 4개 또는 None, 판정 사유).

    - 배경(책상 등) 위 종이가 뚜렷하면 꼭짓점 + "QUAD" → 원근 보정
    - 화면 전체가 작품(스캔·크롭된 이미지)이면 None + "FULL_FRAME" (그대로 사용)
    - 둘 다 아니면 None + "UNCERTAIN" (원근 보정하지 않음, 구성 지표 신뢰도 낮춤)
    """
    w = rgb.shape[1]
    small = resize_max(rgb, 800)
    sh, sw = small.shape[:2]
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), (5, 5), 0)
    area_total = sh * sw
    # 1) 밝기 영역: 종이는 보통 배경보다 밝다 (Otsu → 닫힘 연산으로 그림 내용의 구멍을 메움)
    _, bright = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    k = max(5, min(sh, sw) // 25)
    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8), iterations=2)
    candidates: list[np.ndarray] = []
    contours, _ = cv2.findContours(bright, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates += sorted(contours, key=cv2.contourArea, reverse=True)[:2]
    # 2) 경계선 윤곽 (밝기 차이가 작은 경우)
    edges = cv2.dilate(cv2.Canny(gray, 40, 120), np.ones((3, 3), np.uint8), iterations=2)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates += sorted(contours, key=cv2.contourArea, reverse=True)[:2]
    for c in candidates:
        if cv2.contourArea(c) < 0.25 * area_total:
            continue
        approx = _quad_from_contour(c)
        if approx is None:
            continue
        quad_small = _order_quad(approx)
        _x, _y, qw, qh = cv2.boundingRect(quad_small.astype(np.int32))
        if qw * qh > 0.95 * area_total:
            return None, "FULL_FRAME"  # 사각형이 화면 거의 전체 = 이미 크롭된 작품
        if _plain_background(gray, quad_small):
            return quad_small * (w / sw), "QUAD"
    # 가장자리까지 그림이 꽉 찬 경우: 테두리 띠의 색이 다양하면 작품이 화면 전체
    border = np.concatenate([small[:6].reshape(-1, 3), small[-6:].reshape(-1, 3)])
    return None, ("FULL_FRAME" if border.std() > 18 else "UNCERTAIN")


def warp(rgb: np.ndarray, quad: np.ndarray) -> np.ndarray:
    tl, tr, br, bl = quad
    width = int(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)))
    height = int(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))
    dst = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], np.float32)
    m = cv2.getPerspectiveTransform(quad, dst)
    return cv2.warpPerspective(rgb, m, (width, height), flags=cv2.INTER_AREA)


def trim_uniform_border(rgb: np.ndarray, tol: float = 6.0, max_frac: float = 0.08) -> np.ndarray:
    """가장자리의 단색 띠(스캔 여백·캡처 테두리)만 잘라낸다. 작품 여백을 지우지 않게 최대 8%."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    h, w = gray.shape

    def run(lines: np.ndarray, limit: int) -> int:
        n = 0
        for line in lines[:limit]:
            if line.std() > tol:
                break
            n += 1
        return n

    top = run(gray, int(h * max_frac))
    bottom = run(gray[::-1], int(h * max_frac))
    left = run(gray.T, int(w * max_frac))
    right = run(gray.T[::-1], int(w * max_frac))
    return rgb[top : h - bottom or h, left : w - right or w]


def mask_bottom_band(rgb: np.ndarray, fraction: float) -> np.ndarray:
    """이미지 아래쪽 띠(합격작 출처 캡션 글자)를 잘라낸다. 캡션이 지시문으로 읽히지 않게."""
    if fraction <= 0:
        return rgb
    h = rgb.shape[0]
    return rgb[: h - int(h * fraction)]


def quality(rgb: np.ndarray) -> dict[str, Any]:
    """품질 값 (보정하지 않고 기록만)."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    lap = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    g = gray.astype(np.float32) / 255.0
    mean = float(g.mean())
    white = float((gray >= 250).mean())
    black = float((gray <= 5).mean())
    means = rgb.reshape(-1, 3).astype(np.float32).mean(axis=0)
    cast = float(np.abs(means - means.mean()).max() / max(means.mean(), 1.0))
    flags = []
    if lap < BLUR_LOW:
        flags.append("BLURRY")
    if mean < DARK_MEAN or black > CLIP_RATIO:
        flags.append("TOO_DARK")
    if mean > BRIGHT_MEAN or white > CLIP_RATIO + 0.35:
        flags.append("TOO_BRIGHT")
    if cast > CAST_LIMIT:
        flags.append("COLOR_CAST")  # 정보용: 작품 자체가 한 색조일 수도 있다
    return {
        "sharpness": round(lap, 1),
        "mean_luminance": round(mean, 4),
        "clipped_white": round(white, 4),
        "clipped_black": round(black, 4),
        "color_cast": round(cast, 4),
        "flags": flags,
    }


def prepare(data: bytes, *, max_side: int = 1600, caption_band: float = 0.0) -> Prepared:
    """원본 바이트 → 분석용 이미지 + 품질. 원본 bytes는 바꾸지 않는다."""
    digest = sha256(data)
    rgb, size = load_rgb(data)
    work = resize_max(rgb, max(max_side, 1600) * 2)  # 검출용으로 먼저 적당히 줄임
    del rgb
    quad, paper = find_paper(work)
    if quad is not None:
        work = warp(work, quad)
    work = trim_uniform_border(work)
    work = mask_bottom_band(work, caption_band)
    work = resize_max(work, max_side)
    q = quality(work)
    q["paper"] = paper
    q["caption_band_removed"] = caption_band
    usable = "BLURRY" not in q["flags"] or q["sharpness"] >= BLUR_LOW / 2
    if "TOO_DARK" in q["flags"] and "TOO_BRIGHT" in q["flags"]:
        usable = False
    return Prepared(
        rgb=np.ascontiguousarray(work),
        sha256=digest,
        dhash=dhash(work),
        original_size=size,
        quality=q,
        usable=usable,
        paper_detected=paper in ("QUAD", "FULL_FRAME"),
    )

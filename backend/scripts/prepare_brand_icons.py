"""ART MATE 서비스 로고 → 앱 안 로고·favicon·홈 화면/PWA 아이콘 (v1.7). 원본 SVG는 건드리지 않는다.

    cd backend
    uv run python -m scripts.prepare_brand_icons "../ART MATE 로고.svg" ../frontend

원본: 운영자가 준 SVG (355×355, 1420px PNG 한 장을 내장 — 스크립트·외부 참조 없음을 확인하고 연다).
주황 둥근 사각형 + 고양이가 매달린 흰 A (아이콘형, 워드마크 없음).

- 내장 PNG를 꺼내 본 도형과 떨어진 반투명 잡티(내보내기 잔여물)만 지운다. 색·비율·도형은 그대로.
- 앱 안 로고: src/assets/brand/artmate-logo.png (256px, 투명 바탕, Vite가 해시 파일명으로 배포).
- favicon 16·32·48(.png·.ico)·PWA any 192·512: 도형을 꽉 채운 투명 바탕 (작은 크기에서 잘 보이게).
- apple-touch-icon 180: iOS는 투명을 검게 채우고 모서리를 직접 둥글리므로 불투명 정사각형으로.
  둥근 모서리가 안 들어가게 안쪽을 쓰고, 바깥은 주황 바탕 그라데이션을 이어 칠한다
  (그림 내용은 그대로).
- maskable 512: 같은 방식으로, Android 마스크 안전 영역(가운데 지름 80% 원) 안에
  고양이·A가 들어가게.
"""

from __future__ import annotations

import base64
import io
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

RISKY = re.compile(r"<script|<foreignObject|\son\w+\s*=|javascript:|href=\"https?:|@import", re.I)


def embedded_png(svg_path: Path) -> Image.Image:
    text = svg_path.read_text(encoding="utf-8")
    if RISKY.search(re.sub(r"data:image/png;base64,[^\"]+", "", text)):  # 내장 데이터 밖만 검사
        raise SystemExit("SVG에 스크립트·외부 참조가 있어 쓰지 않는다")
    images = re.findall(r'xlink:href="data:image/png;base64,([^"]+)"', text)
    if len(images) != 1:
        raise SystemExit(f"내장 PNG가 1개여야 한다 (찾은 수 {len(images)})")
    return Image.open(io.BytesIO(base64.b64decode(images[0]))).convert("RGBA")


def clean(im: Image.Image) -> Image.Image:
    """본 도형(가운데와 이어진 불투명 영역)과 그 가장자리만 남기고 떨어진 잡티는 투명하게."""
    alpha = im.getchannel("A")
    solid = alpha.point(lambda a: 255 if a >= 128 else 0)
    w, h = im.size
    ImageDraw.floodfill(solid, (w // 2, h // 2), 128)  # 가운데와 이어진 덩어리 = 128
    main = solid.point(lambda v: 255 if v == 128 else 0)
    keep = main.filter(ImageFilter.MaxFilter(9))  # 안티에일리어싱 가장자리 몇 px 포함
    out = im.copy()
    out.putalpha(Image.fromarray(np.minimum(np.array(alpha), np.array(keep))))
    return out


def tight(im: Image.Image, margin: float) -> Image.Image:
    """도형에 맞춰 자르고 같은 여백의 정사각형 (가운데 정렬, 비율 유지)."""
    box = im.getchannel("A").point(lambda a: 255 if a >= 128 else 0).getbbox()
    assert box is not None
    shape = im.crop(box)
    side = round(max(shape.size) * (1 + 2 * margin))
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(shape, ((side - shape.width) // 2, (side - shape.height) // 2), shape)
    return canvas


def full_bleed(im: Image.Image, inset: float) -> Image.Image:
    """둥근 모서리가 안 보이게 안쪽을 잘라 불투명 정사각형으로 (iOS가 직접 둥글린다)."""
    box = im.getchannel("A").point(lambda a: 255 if a >= 128 else 0).getbbox()
    assert box is not None
    x0, y0, x1, y1 = box
    side = min(x1 - x0, y1 - y0)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    half = round(side * (1 - 2 * inset) / 2)
    return im.crop((cx - half, cy - half, cx + half, cy + half)).convert("RGB")


def on_orange(im: Image.Image, inset: float, content: float) -> Image.Image:
    """안쪽 정사각형(그림 전체 포함)을 content 비율로 놓고, 바깥은 주황 바탕의 그라데이션을
    근사(색마다 x·y 평면 맞춤)해 이어 칠한다. 경계는 부드럽게 섞어 이음매가 보이지 않게."""
    square = np.asarray(full_bleed(im, inset), dtype=np.float64)
    side = square.shape[0]
    n = round(side / content)
    off = (n - side) // 2
    ys, xs = np.mgrid[0:side, 0:side]
    r, g, b = square[..., 0], square[..., 1], square[..., 2]
    orange = (r > 200) & (g > 70) & (g < 180) & (b < 90)  # 흰 A·고양이·수염 제외
    design = np.column_stack([xs[orange] + off, ys[orange] + off, np.ones(orange.sum())])
    gy, gx = np.mgrid[0:n, 0:n]
    canvas = np.empty((n, n, 3))
    for c in range(3):
        coef, *_ = np.linalg.lstsq(design, square[..., c][orange], rcond=None)
        canvas[..., c] = coef[0] * gx + coef[1] * gy + coef[2]
    ramp = max(4, side // 25)
    edge = np.minimum.reduce([xs, ys, side - 1 - xs, side - 1 - ys]).astype(np.float64)
    w = np.clip(edge / ramp, 0, 1)[..., None]
    region = canvas[off : off + side, off : off + side]
    canvas[off : off + side, off : off + side] = square * w + region * (1 - w)
    return Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8))


def save_png(im: Image.Image, path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    im.resize((size, size), Image.Resampling.LANCZOS).save(path, optimize=True)
    print(f"{path} {size}x{size} {path.stat().st_size:,}B")


def main(svg: str, frontend: str) -> None:
    src = clean(embedded_png(Path(svg)))
    root = Path(frontend)
    icons = root / "public" / "icons"
    logo = tight(src, 0.0)
    save_png(logo, root / "src" / "assets" / "brand" / "artmate-logo.png", 256)
    for size in (16, 32, 48):
        save_png(tight(src, 0.0), icons / f"favicon-{size}.png", size)
    tight(src, 0.0).resize((256, 256), Image.Resampling.LANCZOS).save(
        root / "public" / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)]
    )
    print(root / "public" / "favicon.ico", "16·32·48")
    any_icon = tight(src, 0.04)
    save_png(any_icon, icons / "icon-192.png", 192)
    save_png(any_icon, icons / "icon-512.png", 512)
    # 둥근 모서리의 투명 부분이 안 들어가도록 10% 안쪽을 쓰고 주황 바탕으로 넓힌다
    save_png(on_orange(src, 0.10, 0.88), icons / "apple-touch-icon.png", 180)
    # 안전 영역 = 지름 80% 원. 고양이 귀~A 아래까지가 원 안에 들어가도록 정사각형을 62%로
    save_png(on_orange(src, 0.10, 0.62), icons / "icon-maskable-512.png", 512)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])

"""대학 로고 최적화 사본 만들기 (v1.6.3). 원본(campus-logo/)은 건드리지 않는다.

    cd backend
    uv run python -m scripts.prepare_university_logos SRC OUT
    (SRC=../campus-logo, OUT=../frontend/public/university-logos)

- 파일명(대학 약칭) → slug 매핑은 아래 SOURCES 한 곳 (이미지 내용으로 대학 확인함).
- 흰 여백을 잘라 로고만 남기고, 같은 비율 여백의 정사각형(112px, 화면 44~56px의 2배)으로 맞춘다.
  원본 색·비율 유지, 찌그러뜨리지 않음(가운데 정렬). JPEG 원본은 투명 배경이 없어 흰 배경 그대로.
- 출력 폴더는 Git에 올리지 않는다 (frontend/.gitignore). 대학 UI는 상표·사용 승인 대상이라
  공개 저장소·운영 배포에서 뺀다. 승인받은 대학만 frontend 매핑에서 rightsConfirmed를 켠다
  (docs/operations-handbook.md '대학 로고').
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageChops

SOURCES = {
    "건국대": "konkuk",
    "경희대": "khu",
    "국민대": "kookmin",
    "단국대": "dankook-jukjeon",
    "과기대": "seoultech",
    "서울대": "snu",
    "숙명여대": "sookmyung",
    "이화여대": "ewha",
    "중앙대": "cau",
}
SIZE = 112
MARGIN = 0.06  # 정사각형 한 변 대비 여백


def trim(im: Image.Image) -> Image.Image:
    """거의 흰색인 바깥 여백을 잘라 낸다 (JPEG 노이즈를 고려해 임계값 사용)."""
    rgb = im.convert("RGB")
    bg = Image.new("RGB", rgb.size, (255, 255, 255))
    diff = ImageChops.difference(rgb, bg).convert("L").point(lambda v: 255 if v > 18 else 0)
    box = diff.getbbox()
    return rgb.crop(box) if box else rgb


def square(im: Image.Image) -> Image.Image:
    inner = int(SIZE * (1 - 2 * MARGIN))
    im = im.copy()
    im.thumbnail((inner * 4, inner * 4))  # 큰 원본 먼저 줄임
    w, h = im.size
    scale = inner / max(w, h)
    im = im.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
    canvas = Image.new("RGB", (SIZE, SIZE), (255, 255, 255))
    canvas.paste(im, ((SIZE - im.width) // 2, (SIZE - im.height) // 2))
    return canvas


def main(src: Path, out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    missing = []
    for stem, slug in SOURCES.items():
        files = [p for p in src.iterdir() if p.stem == stem]
        if not files:
            missing.append(stem)
            continue
        with Image.open(files[0]) as im:
            square(trim(im)).save(out / f"{slug}.png", optimize=True)
        print(f"{files[0].name} -> {slug}.png ({(out / f'{slug}.png').stat().st_size} bytes)")
    if missing:
        print(f"원본 없음: {missing}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]), Path(sys.argv[2])))

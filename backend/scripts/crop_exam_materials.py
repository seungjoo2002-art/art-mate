"""건국대 2024·2025 실기 문제 이미지에서 주제물 6개를 개별 이미지로 크롭 (원본 픽셀 그대로).

AI 생성·외부 사진 대체 없음. 사물마다 원본에서 넉넉한 탐색 영역을 정하고, 그 안에서 흰 배경이 아닌
픽셀의 경계 상자를 찾아 작은 여백만 남기고 자른다. 비율은 바꾸지 않고 확대하지 않는다.
탐색 영역은 원본 이미지를 직접 보고 정했다 (문제 문구·사물 이름·다른 사물이 들어오지 않는 범위).

usage: uv run python -m scripts.crop_exam_materials .. ../frontend/public/mock-exam-materials/konkuk
원본 두 파일은 저장소 루트에 두되 Git에는 올리지 않는다 (.gitignore). 사본만 커밋해 Vercel에서 제공.
"""

import sys
from pathlib import Path

import numpy as np
from PIL import Image

# (원본 파일, 출력 이름, 탐색 영역 (x0, y0, x1, y1), 배경 판정 임계값)
JOBS = [
    ("건국대 2025 실기문제.jfif", "2025/locking-pliers", (15, 88, 350, 236), 34),
    ("건국대 2025 실기문제.jfif", "2025/carrot", (30, 236, 345, 405), 34),
    ("건국대 2025 실기문제.jfif", "2025/shovel", (360, 88, 585, 412), 34),
    ("건국대 2024 실기문제.png", "2024/oriental-melon", (15, 120, 235, 420), 14),
    ("건국대 2024 실기문제.png", "2024/nail-clipper", (240, 120, 550, 420), 14),
    ("건국대 2024 실기문제.png", "2024/transparent-dispenser", (560, 70, 740, 420), 8),
]
MARGIN = 0.06  # 사물 긴 변의 6% 여백
MAX_SIDE = 720  # 큰 원본만 줄임 (이번 원본은 모두 더 작아 원본 해상도 유지)


def object_box(region: np.ndarray, thr: int) -> tuple[int, int, int, int]:
    """흰 배경과 다른 픽셀의 경계 상자. JPEG 잡티는 행·열에 2픽셀 이상일 때만 인정."""
    diff = 255 - region.min(axis=2)
    mask = diff > thr
    rows = np.where(mask.sum(axis=1) >= 2)[0]
    cols = np.where(mask.sum(axis=0) >= 2)[0]
    return int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1


def main(src_dir: Path, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for src, name, (x0, y0, x1, y1), thr in JOBS:
        img = Image.open(src_dir / src).convert("RGB")
        arr = np.asarray(img)
        bx0, by0, bx1, by1 = object_box(arr[y0:y1, x0:x1], thr)
        bx0, by0, bx1, by1 = bx0 + x0, by0 + y0, bx1 + x0, by1 + y0
        # 여백은 탐색 영역 안에서만 (옆 사물·문구가 들어오지 않게)
        pad = round(max(bx1 - bx0, by1 - by0) * MARGIN)
        box = (max(x0, bx0 - pad), max(y0, by0 - pad), min(x1, bx1 + pad), min(y1, by1 + pad))
        crop = img.crop(box)
        if max(crop.size) > MAX_SIDE:
            crop.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
        dest = out_dir / f"{name}.webp"
        dest.parent.mkdir(parents=True, exist_ok=True)
        crop.save(dest, "WEBP", quality=90, method=6)
        print(name, "object", (bx0, by0, bx1, by1), "crop", box, "size", crop.size)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))

"""합격작 원본·분석본 비공개 저장소 (로컬 파일).

- 기본 위치 `data/mock_exam/private/store/` (git 제외). 학생 API는 이 저장소를 읽지 않는다.
- 키는 내용 해시 기반이라 같은 이미지를 두 번 저장하지 않는다. 원본은 받은 바이트 그대로 저장한다.
- 운영에서 여러 서버가 같은 파일을 써야 하면 같은 인터페이스로 비공개 버킷 구현을 붙인다
  (합격작 분석은 관리자 CLI에서 돌리므로 API 서버는 이 파일에 접근할 필요가 없다).
"""

from __future__ import annotations

import os
from pathlib import Path


class PrivateStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ValueError("invalid store key")
        return path

    def put(self, key: str, data: bytes) -> str:
        """이미 같은 키가 있으면 덮어쓰지 않는다 (원본 보존)."""
        path = self._path(key)
        if path.exists():
            return key
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        return key

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

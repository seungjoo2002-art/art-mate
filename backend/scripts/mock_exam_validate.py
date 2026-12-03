"""실기 모의고사 데이터 파일 검사 (DB에 접속하지 않음). 가져오기 전에 먼저 돌린다.

    uv run python -m scripts.mock_exam_validate data/mock_exam/real/konkuk.json
    uv run python -m scripts.mock_exam_validate \\
        --accepted-works data/mock_exam/private/accepted_works.json \\
        --catalog data/mock_exam/real/konkuk.json

- 카탈로그 JSON: 키·값 종류·글자 수(DB 열 길이)·중복 키·학년도 범위·VERIFIED 출처·
  경향 문구(숫자 금지)·템플릿 자리표시자(`<...>`)가 남았는지
- 합격작 목록 JSON: 실기고사 키가 카탈로그에 있는지, 이미지 파일이 있고 열리는지,
  같은 실기고사 안 중복 이미지, 출처·이용 권한 기재, 해상도
오류가 있으면 종료 코드 1. 경고는 가져오기를 막지 않는다.
자세한 작성법: docs/mock-exam-data-guide.md
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.models.artwork import MAX_WORK_MINUTES
from app.models.enums import (
    AdmissionTrack,
    CatalogDataStatus,
    DepartmentMappingStatus,
    ExamDataPurpose,
    MockExamUnitKind,
    PracticalType,
    PublicationStatus,
)

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,59}$")
PLACEHOLDER = re.compile(r"<[^<>]{1,80}>")
DIGIT = re.compile(r"\d")
YEARS = range(2000, 2101)
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
MIN_LONG_SIDE = 1500  # 합격작 분석용 권장 최소 해상도 (긴 변, px)

# DB 열 길이 (app/models/mock_exam.py)
UNIVERSITY_LEN = {
    "name": 100,
    "campus": 50,
    "logo_url": 500,
    "logo_source": 300,
    "source_note": 500,
}
UNIT_LEN = {"name": 100, "description": 500}
EXAM_LEN = {
    "source_campus": 50,
    "student_notice": 300,
    "title": 200,
    "topic": 200,
    "materials_text": 500,
    "conditions": 1000,
    "allowed_materials": 300,
    "paper_size": 50,
    "problem_image_url": 500,
    "source_note": 500,
}
MATERIAL_LEN = {"image_url": 500, "caption": 200, "source_note": 300}
ACCEPTED_LEN = {"source": 300, "usage_rights": 300, "note": 500}


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def error(self, where: str, msg: str) -> None:
        self.errors.append(f"{where}: {msg}")

    def warn(self, where: str, msg: str) -> None:
        self.warnings.append(f"{where}: {msg}")


def _enum(report: Report, where: str, value: Any, enum: type, *, nullable: bool = False) -> None:
    if value is None and nullable:
        return
    allowed = [m.value for m in enum]  # type: ignore[attr-defined]
    if value not in allowed:
        report.error(where, f"{value!r}는 허용되지 않음 (가능: {', '.join(allowed)})")


def _lengths(report: Report, where: str, data: dict[str, Any], limits: dict[str, int]) -> None:
    for key, limit in limits.items():
        value = data.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            report.error(where, f"{key}는 문자열이어야 함")
        elif len(value) > limit:
            report.error(where, f"{key}가 {len(value)}자 (최대 {limit}자)")
        elif not value.strip():
            report.error(where, f"{key}가 비어 있음 (모르면 키를 빼거나 null)")


def _placeholders(report: Report, where: str, value: Any) -> None:
    if isinstance(value, str) and PLACEHOLDER.search(value):
        report.error(where, f"템플릿 자리표시자가 남아 있음: {PLACEHOLDER.search(value)[0]}")  # type: ignore[index]
    elif isinstance(value, dict):
        for k, v in value.items():
            if not k.startswith("_"):
                _placeholders(report, f"{where}.{k}", v)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _placeholders(report, f"{where}[{i}]", v)


def _year(report: Report, where: str, value: Any, *, nullable: bool = False) -> None:
    if value is None and nullable:
        return
    if not isinstance(value, int) or isinstance(value, bool) or value not in YEARS:
        report.error(where, f"학년도 {value!r}가 올바르지 않음 (2000~2100 정수)")


def _url(report: Report, where: str, value: Any) -> None:
    """https:// 주소 또는 같은 사이트 정적 파일 경로 (/로 시작, //·.. 없음: 프론트 public/ 아래)"""
    ok = isinstance(value, str) and (
        value.startswith("https://")
        or (value.startswith("/") and not value.startswith("//") and ".." not in value)
    )
    if value is not None and not ok:
        report.error(where, "이미지 주소는 https:// 또는 /로 시작하는 사이트 경로여야 함")


def _trend(report: Report, where: str, trend: Any) -> None:
    if trend is None:
        return
    if not isinstance(trend, dict) or not isinstance(trend.get("summary"), str):
        report.error(where, "trend는 {'tags': [...], 'summary': '...'} 형식")
        return
    summary = trend["summary"]
    if len(summary) > 300:
        report.error(where, f"경향 요약이 {len(summary)}자 (최대 300자)")
    tags = trend.get("tags", [])
    if not isinstance(tags, list) or any(not isinstance(t, str) or len(t) > 30 for t in tags):
        report.error(where, "tags는 30자 이하 문자열 목록")
        tags = []
    # 학생 화면 문구: 수치·점수·비율을 쓰지 않는다
    for text in [summary, *tags]:
        if DIGIT.search(text):
            report.error(where, f"경향 문구에 숫자가 있음 (학생에게는 글로만): {text[:40]!r}")
    _enum(report, f"{where}.status", trend.get("status", "DRAFT"), PublicationStatus)
    if "data_status" in trend:
        _enum(report, f"{where}.data_status", trend["data_status"], CatalogDataStatus)
    if len(str(trend.get("basis_note") or "")) > 200:
        report.error(where, "basis_note 최대 200자")


def validate_catalog(doc: Any, report: Report | None = None, name: str = "catalog") -> Report:
    report = report or Report()
    if not isinstance(doc, dict) or not isinstance(doc.get("universities"), list):
        report.error(name, "최상위는 {'universities': [...]} 형식")
        return report
    _placeholders(report, name, doc)
    slugs: set[str] = set()
    for ui, u in enumerate(doc["universities"]):
        where = f"{name}.universities[{ui}]"
        if not isinstance(u, dict):
            report.error(where, "객체여야 함")
            continue
        slug = u.get("slug")
        if not isinstance(slug, str) or not SLUG.match(slug):
            report.error(where, f"slug {slug!r}: 영문 소문자·숫자·하이픈 2~60자")
            continue
        where = f"{name}:{slug}"
        if slug in slugs:
            report.error(where, "같은 파일에 slug가 두 번 나옴")
        slugs.add(slug)
        if slug.startswith("test-"):
            report.warn(where, "test- 로 시작하는 slug는 테스트 전용 (운영에서 숨김·가져오기 거부)")
        _lengths(report, where, u, UNIVERSITY_LEN)
        status = u.get("data_status")
        if status is not None:
            _enum(report, f"{where}.data_status", status, CatalogDataStatus)
        if status == CatalogDataStatus.VERIFIED and not u.get("source_note"):
            report.error(where, "VERIFIED이면 source_note(확인한 모집요강 등)가 필요함")
        if u.get("logo_url") and not u.get("logo_source"):
            report.error(where, "logo_url을 넣으면 logo_source(사용 승인 근거)도 필요함")
        _url(report, f"{where}.logo_url", u.get("logo_url"))
        _trend(report, f"{where}.trend", u.get("trend"))
        units = u.get("units", [])
        kinds = [x.get("kind") for x in units if isinstance(x, dict) and x.get("is_active", True)]
        if MockExamUnitKind.UNIFIED in kinds and len(kinds) > 1:
            report.error(where, "UNIFIED(통합 실기) 단위가 있으면 활성 단위는 그것 하나여야 함")
        names: set[str] = set()
        for di, d in enumerate(u.get("departments", [])):
            d = {"name": d} if isinstance(d, str) else d
            dw = f"{where}.departments[{di}]"
            if (
                not isinstance(d, dict)
                or not isinstance(d.get("name"), str)
                or not d["name"].strip()
            ):
                report.error(dw, "학과는 문자열 또는 {'name': ...}")
            elif d["name"] in names:
                report.error(dw, f"학과 {d['name']!r}가 두 번 나옴")
            else:
                names.add(d["name"])
        unit_names: set[str] = set()
        for xi, x in enumerate(units):
            _unit(report, f"{where}.units[{xi}]", x, unit_names)
    return report


def _unit(report: Report, where: str, x: Any, names: set[str]) -> None:
    if not isinstance(x, dict) or not isinstance(x.get("name"), str):
        report.error(where, "단위는 name이 있는 객체")
        return
    where = f"{where}({x['name']})"
    if x["name"] in names:
        report.error(where, "같은 대학에 단위 name이 두 번 나옴")
    names.add(x["name"])
    _lengths(report, where, x, UNIT_LEN)
    if "kind" in x:
        _enum(report, f"{where}.kind", x["kind"], MockExamUnitKind)
    elif x.get("is_active") is not False:
        report.error(
            where, "kind 필수 (DEPARTMENT·GROUP·COLLEGE·UNIFIED). 숨기기만 할 때는 is_active: false"
        )
    if "data_status" in x:
        _enum(report, f"{where}.data_status", x["data_status"], CatalogDataStatus)
    _trend(report, f"{where}.trend", x.get("trend"))
    dept_keys: set[tuple[Any, Any]] = set()
    for di, d in enumerate(x.get("departments", [])):
        d = {"name": d} if isinstance(d, str) else d
        dw = f"{where}.departments[{di}]"
        if not isinstance(d, dict) or not isinstance(d.get("name"), str) or not d["name"].strip():
            report.error(dw, "학과는 문자열 또는 {'name': ...}")
            continue
        if len(d["name"]) > 100:
            report.error(dw, "학과명 최대 100자")
        if (d["name"], d.get("first_year")) in dept_keys:
            report.error(dw, f"같은 단위에 학과 {d['name']!r}가 두 번 나옴")
        dept_keys.add((d["name"], d.get("first_year")))
        if "mapping_status" in d:
            _enum(report, f"{dw}.mapping_status", d["mapping_status"], DepartmentMappingStatus)
        if d.get("mapping_status") in ("DEMO", "SOURCE_DATA") and not d.get("mapping_note"):
            report.error(dw, "mapping_status가 DEMO·SOURCE_DATA면 mapping_note(근거·사유) 필요")
        _year(report, f"{dw}.first_year", d.get("first_year"), nullable=True)
        _year(report, f"{dw}.last_year", d.get("last_year"), nullable=True)
        first, last = d.get("first_year"), d.get("last_year")
        if isinstance(first, int) and isinstance(last, int) and first > last:
            report.error(dw, "first_year가 last_year보다 큼")
    if x.get("kind") == MockExamUnitKind.DEPARTMENT and len(x.get("departments", [])) > 1:
        report.warn(where, "DEPARTMENT(학과별)인데 학과가 여럿 → GROUP이 맞는지 확인")
    keys: set[tuple[Any, ...]] = set()
    for ei, e in enumerate(x.get("exams", [])):
        _exam(report, f"{where}.exams[{ei}]", e, keys)


def _exam(report: Report, where: str, e: Any, keys: set[tuple[Any, ...]]) -> None:
    if not isinstance(e, dict):
        report.error(where, "객체여야 함")
        return
    for required in ("admission_year", "track", "title"):
        if required not in e:
            report.error(where, f"{required} 필수 (실기고사 키 = 학년도·전형·title)")
    _year(report, f"{where}.admission_year", e.get("admission_year"))
    _enum(report, f"{where}.track", e.get("track"), AdmissionTrack)
    if "practical_type" in e:
        _enum(report, f"{where}.practical_type", e["practical_type"], PracticalType, nullable=True)
    if "data_status" in e:
        _enum(report, f"{where}.data_status", e["data_status"], CatalogDataStatus)
    if "data_purpose" in e:
        _enum(report, f"{where}.data_purpose", e["data_purpose"], ExamDataPurpose)
    if e.get("data_purpose") == ExamDataPurpose.DEMO_SHOWCASE and not e.get("student_notice"):
        report.error(where, "DEMO_SHOWCASE면 student_notice(화면 출처 안내) 필요")
    if e.get("data_status") == CatalogDataStatus.VERIFIED and not e.get("source_note"):
        report.error(where, "VERIFIED이면 source_note(출처)가 필요함")
    _lengths(report, where, e, EXAM_LEN)
    limit = e.get("time_limit_minutes")
    if limit is not None and (
        not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_WORK_MINUTES
    ):
        report.error(where, f"time_limit_minutes는 1~{MAX_WORK_MINUTES} 정수 (분)")
    _url(report, f"{where}.problem_image_url", e.get("problem_image_url"))
    for mi, m in enumerate(e.get("materials", [])):
        mw = f"{where}.materials[{mi}]"
        if not isinstance(m, dict) or "image_url" not in m:
            report.error(mw, "제시 소재는 {'image_url': ...}")
            continue
        _lengths(report, mw, m, MATERIAL_LEN)
        _url(report, f"{mw}.image_url", m["image_url"])
    key = (e.get("admission_year"), e.get("track"), e.get("title"))
    if key in keys:
        report.error(where, f"같은 단위에 같은 실기고사 키가 두 번 나옴: {key}")
    keys.add(key)


def exam_keys(docs: Iterable[dict[str, Any]]) -> set[tuple[str, str, int, str, str]]:
    """(대학 slug, 단위 name, 학년도, 전형, title)"""
    return {
        (u.get("slug"), x.get("name"), e.get("admission_year"), e.get("track"), e.get("title"))
        for doc in docs
        for u in doc.get("universities", [])
        for x in u.get("units", [])
        for e in x.get("exams", [])
    }


def validate_accepted_works(
    doc: Any,
    catalog_keys: set[tuple[str, str, int, str, str]],
    base_dir: Path,
    report: Report | None = None,
    name: str = "accepted_works",
) -> Report:
    """합격작 목록 검사. 이미지 경로는 이 JSON 파일이 있는 폴더 기준."""
    from PIL import Image, UnidentifiedImageError

    report = report or Report()
    if not isinstance(doc, dict) or not isinstance(doc.get("accepted_works"), list):
        report.error(name, "최상위는 {'accepted_works': [...]} 형식")
        return report
    _placeholders(report, name, doc)
    seen: dict[tuple[Any, ...], str] = {}
    for i, w in enumerate(doc["accepted_works"]):
        where = f"{name}[{i}]"
        if not isinstance(w, dict):
            report.error(where, "객체여야 함")
            continue
        exam = w.get("exam", {})
        key = (
            exam.get("university_slug"),
            exam.get("unit_name"),
            exam.get("admission_year"),
            exam.get("track"),
            exam.get("exam_title"),
        )
        if key not in catalog_keys:
            report.error(
                where, f"카탈로그에 없는 실기고사: {key} (--catalog로 해당 JSON을 함께 지정)"
            )
        for required in ("file", "source", "usage_rights"):
            if not w.get(required):
                report.error(where, f"{required} 필수")
        _lengths(report, where, w, ACCEPTED_LEN)
        if "data_status" in w:
            _enum(report, f"{where}.data_status", w["data_status"], CatalogDataStatus)
        file = w.get("file")
        if not isinstance(file, str):
            continue
        path = (base_dir / file).resolve()
        where = f"{where}({file})"
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            report.error(where, "JPG·PNG·WEBP만 (HEIC는 JPG로 변환)")
            continue
        if not path.is_file():
            report.error(where, "파일이 없음")
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if (key, digest) in seen:
            report.error(where, f"같은 실기고사에 같은 이미지가 이미 있음: {seen[(key, digest)]}")
        seen[(key, digest)] = file
        try:
            with Image.open(path) as img:
                img.verify()
            with Image.open(path) as img:
                long_side = max(img.size)
        except (UnidentifiedImageError, OSError):
            report.error(where, "이미지를 열 수 없음")
            continue
        if long_side < MIN_LONG_SIDE:
            report.warn(where, f"해상도가 낮음 (긴 변 {long_side}px < 권장 {MIN_LONG_SIDE}px)")
    return report


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("catalogs", nargs="*", type=Path, help="검사할 카탈로그 JSON")
    parser.add_argument("--accepted-works", type=Path, help="합격작 목록 JSON")
    parser.add_argument(
        "--catalog", type=Path, action="append", default=[], help="합격작 키 확인용 카탈로그"
    )
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):  # Windows 콘솔에서도 한글이 깨지지 않게
        sys.stdout.reconfigure(encoding="utf-8")
    report = Report()
    docs = []
    for path in [*args.catalogs, *args.catalog]:
        doc = _load(path)
        docs.append(doc)
        if path in args.catalogs:
            validate_catalog(doc, report, path.name)
    if args.accepted_works:
        validate_accepted_works(
            _load(args.accepted_works),
            exam_keys(docs),
            args.accepted_works.parent,
            report,
            args.accepted_works.name,
        )
    for w in report.warnings:
        print(f"[경고] {w}")
    for e in report.errors:
        print(f"[오류] {e}")
    print(f"오류 {len(report.errors)}개, 경고 {len(report.warnings)}개")
    raise SystemExit(1 if report.errors else 0)


if __name__ == "__main__":
    main()

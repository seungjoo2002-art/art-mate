"""실기 모의고사 데이터 파일 검사 (DB 없이): 현재 데이터·템플릿·오류 검출."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

from PIL import Image

from scripts.mock_exam_validate import exam_keys, validate_accepted_works, validate_catalog

DATA = Path(__file__).resolve().parents[1] / "data" / "mock_exam"
TEMPLATES = DATA / "templates"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def fill_template(value: Any) -> Any:
    """자리표시자 <...>를 숫자 없는 값으로 채운다 (테스트·문서 예시용)."""
    if isinstance(value, str):
        return re.sub(r"<[^<>]{1,80}>", "채운 값", value)
    if isinstance(value, dict):
        return {k: fill_template(v) for k, v in value.items()}
    if isinstance(value, list):
        return [fill_template(v) for v in value]
    return value


def filled_catalog() -> dict[str, Any]:
    doc = fill_template(_load(TEMPLATES / "catalog.template.json"))
    konkuk, other = doc["universities"]
    names = ["커뮤니케이션디자인학과", "디자인대학 공동 실기"]
    for unit, name in zip(konkuk["units"][2:], names, strict=True):
        unit["name"] = name
    konkuk["units"][2]["exams"][0]["title"] = "기초디자인 (1교시)"
    other["slug"] = "example-unified"
    other["name"] = "예시통합대학교"
    konkuk["units"][2]["departments"] = ["커뮤니케이션디자인학과"]
    konkuk["units"][3]["departments"][0] = "산업디자인학과"
    konkuk["units"][3]["departments"][1]["name"] = "의상디자인학과"
    other["units"][0]["departments"] = ["시각디자인학과", "공예학과"]
    return doc


def test_current_data_files_are_valid() -> None:
    for name in ("universities", "demo", "test_only", "real/konkuk"):
        report = validate_catalog(_load(DATA / f"{name}.json"), name=name)
        assert report.errors == [], report.errors
    warnings = validate_catalog(_load(DATA / "test_only.json")).warnings
    assert any("테스트 전용" in w for w in warnings)


def test_unfilled_template_is_rejected_and_filled_template_passes() -> None:
    template = _load(TEMPLATES / "catalog.template.json")
    errors = validate_catalog(template).errors
    assert errors and any("자리표시자" in e for e in errors)
    assert validate_catalog(filled_catalog()).errors == []


def test_catalog_errors_are_reported() -> None:
    doc = filled_catalog()
    konkuk = doc["universities"][0]
    dept = konkuk["units"][2]
    exam = dept["exams"][0]
    bad = copy.deepcopy(doc)
    b_konkuk = bad["universities"][0]
    b_dept, b_group = b_konkuk["units"][2], b_konkuk["units"][3]
    b_exam = b_dept["exams"][0]
    b_exam["track"] = "SUSI"
    b_exam["time_limit_minutes"] = 0
    b_exam["source_note"] = None
    b_exam["title"] = "가" * 201
    b_dept["exams"].append(copy.deepcopy(exam))
    b_dept["exams"].append(copy.deepcopy(exam))
    b_group["trend"]["summary"] = "합격작 80%가 보색 대비"
    b_konkuk["logo_url"] = "https://example.invalid/logo.png"
    b_exam["problem_image_url"] = "//example.invalid/problem.png"  # 다른 사이트(프로토콜 상대 주소)
    b_konkuk["units"].append({"name": "새 단위", "departments": ["학과"]})
    b_other = bad["universities"][1]
    b_other["units"].append({"name": "추가 단위", "kind": "DEPARTMENT"})
    b_other["units"][0]["departments"] = [
        {"name": "학과", "first_year": 2026, "last_year": 2024},
        "공예학과",
        "공예학과",
    ]

    errors = "\n".join(validate_catalog(bad).errors)
    for expected in (
        "'SUSI'는 허용되지 않음",
        "time_limit_minutes는 1~",
        "VERIFIED이면 source_note",
        "title가 201자",
        "같은 실기고사 키가 두 번",
        "경향 문구에 숫자",
        "logo_source",
        "kind 필수",
        "UNIFIED(통합 실기) 단위가 있으면",
        "first_year가 last_year보다 큼",
        "학과 '공예학과'가 두 번",
        "사이트 경로여야 함",
    ):
        assert expected in errors, expected


def test_template_hides_every_konkuk_demo_unit_by_exact_name() -> None:
    """템플릿의 '숨기기' 항목 이름이 demo.json 단위 이름과 정확히 같아야 실제로 숨겨진다."""
    demo = next(u for u in _load(DATA / "demo.json")["universities"] if u["slug"] == "konkuk")
    template = _load(TEMPLATES / "catalog.template.json")["universities"][0]
    hidden = {x["name"] for x in template["units"] if x.get("is_active") is False}
    assert hidden == {x["name"] for x in demo["units"]}


def _image(path: Path, size: tuple[int, int], color: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)


def test_accepted_works_manifest(tmp_path: Path) -> None:
    catalog = filled_catalog()
    keys = exam_keys([catalog])
    manifest = fill_template(_load(TEMPLATES / "accepted_works.template.json"))
    item = manifest["accepted_works"][0]
    item["exam"]["unit_name"] = "커뮤니케이션디자인학과"
    item["exam"]["exam_title"] = "기초디자인 (1교시)"
    item["file"] = "images/001.jpg"
    _image(tmp_path / "images" / "001.jpg", (2400, 1700), (200, 30, 30))
    report = validate_accepted_works(manifest, keys, tmp_path)
    assert report.errors == [] and report.warnings == []

    dup = copy.deepcopy(item)
    small = copy.deepcopy(item) | {"file": "images/002.png"}
    _image(tmp_path / "images" / "002.png", (800, 600), (30, 30, 200))
    missing = copy.deepcopy(item) | {"file": "images/없음.jpg"}
    wrong_exam = copy.deepcopy(item)
    wrong_exam["exam"]["track"] = "EARLY"
    no_rights = copy.deepcopy(item) | {"usage_rights": ""}
    heic = copy.deepcopy(item) | {"file": "images/003.heic"}
    manifest["accepted_works"] += [dup, small, missing, wrong_exam, no_rights, heic]
    report = validate_accepted_works(manifest, keys, tmp_path)
    errors = "\n".join(report.errors)
    for expected in (
        "같은 이미지가 이미 있음",
        "파일이 없음",
        "카탈로그에 없는 실기고사",
        "usage_rights 필수",
        "JPG·PNG·WEBP만",
    ):
        assert expected in errors, expected
    assert any("해상도가 낮음" in w for w in report.warnings)

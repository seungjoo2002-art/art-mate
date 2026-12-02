"""실기 모의고사 합격작 분석 CLI (v1.5, 관리자용). 외부 AI 호출은 모두 mock_exam_ai_calls에 기록되고
누적 추정 비용이 MOCK_EXAM_BUDGET_USD를 넘으면 멈춘다. 작품마다 커밋하므로 중단해도 이어서 실행된다.

    uv run python -m scripts.mock_exam_analyze models                       # 사용 가능한 Gemini 모델 (무료)
    uv run python -m scripts.mock_exam_analyze register data/mock_exam/private/accepted_works.json
    uv run python -m scripts.mock_exam_analyze metrics --year 2024          # OpenCV 지표만 (외부 호출 없음)
    uv run python -m scripts.mock_exam_analyze compare-models --models gemini-3.8-flash,gemini-3.1-pro-preview
    uv run python -m scripts.mock_exam_analyze analyze --year 2024 --model <모델>   # 후보 탐색 + 작품별 특징
    uv run python -m scripts.mock_exam_analyze aggregate --year 2024 --model <모델>  # 자체 통계 (외부 호출 없음)
    uv run python -m scripts.mock_exam_analyze holdout --year 2024 --model <모델>    # 홀드아웃 비교 피드백
    uv run python -m scripts.mock_exam_analyze trend --model <모델> --trend-model <모델> --publish
    uv run python -m scripts.mock_exam_analyze status

실기고사 지정 기본값: 건국대학교 공통 실기 그룹 수시 (--university/--unit/--track/--title로 바꿈).
보고서(JSON)는 data/mock_exam/private/reports/ 에 쓴다 (git 제외).
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import statistics
import sys
import time
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import create_database
from app.mock_exam_analysis import aggregate, imaging, metrics, prompts
from app.mock_exam_analysis.gemini_vision import GeminiVisionClient, estimate_cost
from app.mock_exam_analysis.openai_vision import build_vision
from app.mock_exam_analysis.store import PrivateStore
from app.mock_exam_analysis.taxonomy import BY_KEY, FEATURES
from app.models.enums import AnalysisRunStatus, MockExamAiPurpose
from app.models.mock_exam import AcceptedWork, MockExamAiCall
from app.services.mock_exam_analysis import (
    AcceptedWorkPipeline,
    AiCalls,
    AnalysisError,
    BudgetExceeded,
    QuotaExhausted,
    analyze_student_image,
    exam_candidates,
)

DEFAULT_UNIT = "공통 실기 그룹 (산업·실내·패션·조형예술)"
REPORTS = Path("data/mock_exam/private/reports")

# 메트릭과 모순되는 '관찰' 판정 (존재하지 않는 특징을 만든 경우의 근사 지표 — 판정 자체는 아님)
CONTRADICTIONS = {
    "color.high_saturation": lambda v: v["saturation_mean"] < 0.18,
    "comp.full_frame_occupancy": lambda v: v["content_occupancy"] < 0.45,
    "comp.intentional_negative_space": lambda v: v["content_occupancy"] > 0.92,
    "tone.strong_value_contrast": lambda v: v["luminance_std"] < 0.14,
    "comp.diagonal_dynamic": lambda v: v["diagonal_share"] < 0.2,
}


def exam_key(args: argparse.Namespace, year: int) -> dict[str, Any]:
    return {
        "university_slug": args.university,
        "unit_name": args.unit,
        "admission_year": year,
        "track": args.track,
        "exam_title": args.title,
    }


def write_report(name: str, data: Any) -> Path:
    REPORTS.mkdir(parents=True, exist_ok=True)
    path = REPORTS / f"{name}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return path


async def spent_line(ai: AiCalls) -> str:
    return f"누적 추정 비용 US${await ai.spent():.4f} / 상한 US${ai.settings.mock_exam_budget_usd}"


QUOTA_PROBE_MODELS = (
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-3.1-pro-preview",
    "gemini-2.5-pro",
    "gemini-4-hydrogen",
)


async def cmd_quota(settings: Any, args: argparse.Namespace) -> None:
    """모델마다 아주 짧은 글 요청 1번으로 지금 쓸 수 있는지 확인 (무료 할당량 1회씩 소모, 이미지 없음).
    남은 할당량 숫자는 API로 알 수 없다 (AI Studio에서만 표시) → 사용 가능/소진(다시 열리는 시각)만 기록."""
    import httpx

    key = settings.gemini_api_key.get_secret_value()
    base = str(settings.gemini_api_base).rstrip("/")
    rows = []
    async with httpx.AsyncClient(timeout=60) as client:
        for model in args.models.split(",") if args.models else QUOTA_PROBE_MODELS:
            try:
                r = await client.post(
                    f"{base}/models/{model}:generateContent",
                    headers={"x-goog-api-key": key},
                    json={
                        "contents": [{"parts": [{"text": "OK라고만 답해."}]}],
                        "generationConfig": {"maxOutputTokens": 16},
                    },
                )
            except httpx.HTTPError as exc:
                rows.append({"model": model, "state": f"TIMEOUT:{type(exc).__name__}"})
                print(f"{model:28} TIMEOUT")
                continue
            row: dict[str, Any] = {"model": model, "http": r.status_code}
            try:
                body = r.json()
            except ValueError:
                body = {}
            err = body.get("error") or {}
            if r.status_code == 200:
                row["state"] = "AVAILABLE"
            elif r.status_code == 429:
                row["state"] = "QUOTA_EXHAUSTED"
                for d in err.get("details") or []:
                    if d.get("@type", "").endswith("RetryInfo"):
                        row["retry_after"] = d.get("retryDelay")
                    for v in d.get("violations") or []:
                        row.setdefault("quota_ids", []).append(v.get("quotaId"))
            elif r.status_code == 404:
                row["state"] = "NOT_FOUND"
            elif r.status_code == 503:
                row["state"] = "OVERLOADED"
            else:
                row["state"] = f"ERROR:{err.get('status')}"
            rows.append(row)
            print(
                f"{model:28} {row['state']:16} {row.get('retry_after') or ''} {','.join(q for q in row.get('quota_ids', []) if q)[:90]}"
            )
    write_report("quota", {"checked_at": time.strftime("%Y-%m-%d %H:%M:%S"), "models": rows})


async def cmd_models(settings: Any, args: argparse.Namespace) -> None:
    client = GeminiVisionClient(settings)
    models = await client.list_models()
    wanted = [
        m
        for m in models
        if "gemini" in m["id"]
        and not any(x in m["id"] for x in ("tts", "image", "embedding", "audio", "live"))
    ]
    for m in sorted(wanted, key=lambda m: m["id"]):
        print(
            f"{m['id']:40} in={m['input_limit']} out={m['output_limit']} thinking={m['thinking']}"
        )
    write_report("models", wanted)


def perturb(jpeg: bytes) -> bytes:
    """촬영 환경 변화 흉내: 3도 회전·약간 밝게·원근 살짝·JPEG 압축 (같은 작품, 다른 사진)."""
    import cv2
    import numpy as np
    from PIL import Image

    rgb = np.asarray(Image.open(io.BytesIO(jpeg)).convert("RGB"))
    h, w = rgb.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), 3, 1.03)
    rgb = cv2.warpAffine(rgb, m, (w, h), borderMode=cv2.BORDER_REPLICATE)
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = np.float32([[w * 0.02, h * 0.01], [w * 0.99, 0], [w, h], [0, h * 0.98]])
    rgb = cv2.warpPerspective(
        rgb, cv2.getPerspectiveTransform(src, dst), (w, h), borderMode=cv2.BORDER_REPLICATE
    )
    rgb = np.clip(rgb.astype(np.float32) * 1.12 + 6, 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="JPEG", quality=72)
    return buf.getvalue()


def _run_stats(parsed: dict[str, Any], values: dict[str, float]) -> dict[str, Any]:
    feats = parsed["features"]
    observed = {k for k, v in feats.items() if v["observation"] == "OBSERVED"}
    uncertain = sum(1 for v in feats.values() if v["observation"] == "UNCERTAIN")
    evid = [len(v["evidence"]) for v in feats.values() if v["observation"] == "OBSERVED"]
    region = sum(
        1 for v in feats.values() if v["observation"] == "OBSERVED" and v["region"].strip()
    )
    contra = [k for k, f in CONTRADICTIONS.items() if k in observed and f(values)]
    return {
        "observed": sorted(observed),
        "uncertain": uncertain,
        "evidence_chars_avg": round(statistics.fmean(evid), 1) if evid else 0,
        "region_rate": round(region / len(observed), 3) if observed else 0,
        "metric_contradictions": contra,
        "new_features": [n["name"] for n in parsed["new_features"]],
    }


def _agreement(a: dict[str, Any], b: dict[str, Any]) -> dict[str, float]:
    sa, sb = set(a["observed"]), set(b["observed"])
    jac = len(sa & sb) / len(sa | sb) if sa | sb else 1.0
    return {"jaccard_observed": round(jac, 3)}


async def cmd_compare(pipe: AcceptedWorkPipeline, settings: Any, args: argparse.Namespace) -> None:
    """대표 표본 비교: 모델 × (OpenCV 보조 없음/있음) × 반복 (병렬). 결과는 DB 특징에 저장하지 않는다(실험).

    --reuse NAME[,NAME]: 이전 보고서에서 같은 표본·반복이 다 끝난 설정은 다시 호출하지 않고 재사용한다.
    """
    models = args.models.split(",")
    sample: list[AcceptedWork] = []
    async with pipe.sf() as s:
        for year in args.years:
            exam = await pipe.resolve_exam(s, exam_key(args, year))
            works = await pipe._works(s, exam.id)
            step = max(1, len(works) // args.sample)
            sample += works[::step][: args.sample]
    names = [w.original_filename for w in sample]
    print(f"표본 {len(sample)}장: {names}")
    previous: dict[str, Any] = {}
    path = REPORTS / "model_comparison.json"
    if path.exists():
        previous = json.loads(path.read_text(encoding="utf-8"))
    report: dict[str, Any] = {"sample": names, "configs": {}, "reused": []}
    values_by_work: dict[str, dict[str, float]] = {}
    for w in sample:
        values_by_work[str(w.id)] = metrics.key_values(await _metrics(pipe, w.id))
    gate = asyncio.Semaphore(settings.mock_exam_concurrency)

    async def run(w: AcceptedWork, model: str, use_metrics: bool, r: int) -> dict[str, Any] | None:
        async with gate:
            name = f"{model}{'+opencv' if use_metrics else ''}"
            try:
                out = await pipe.analyze_work(
                    w.id,
                    model,
                    [],
                    use_metrics=use_metrics,
                    persist=False,
                    label=f"cmp:{name}:r{r}",
                )
            except AnalysisError as exc:
                print(f"  {name} {w.original_filename} r{r}: 실패 {exc.code}")
                return {"error": exc.code}
            resp = out["response"]
            st = _run_stats(out["parsed"], values_by_work[str(w.id)]) | {
                "latency_ms": resp.latency_ms,
                "input_tokens": resp.input_tokens,
                "output_tokens": resp.output_tokens,
                "cost": float(estimate_cost(model, resp.input_tokens, resp.output_tokens)),
            }
            print(
                f"  {name} {w.original_filename} r{r}: 관찰 {len(st['observed'])} 불확실 {st['uncertain']} "
                f"모순 {len(st['metric_contradictions'])} {resp.latency_ms}ms"
            )
            return st

    reuse = set(filter(None, (args.reuse or "").split(",")))
    for model in models:
        for use_metrics in (False, True):
            name = f"{model}{'+opencv' if use_metrics else ''}"
            old = (previous.get("configs") or {}).get(name)
            if (
                name in reuse
                and old
                and previous.get("sample") == names
                and all(
                    len([x for x in w["runs"] if "observed" in x]) >= args.repeats
                    for w in old["runs"]
                )
            ):
                report["configs"][name] = old
                report["reused"].append(name)
                print(f"  {name}: 이전 결과 재사용 (같은 표본·프롬프트·모델)")
                continue
            jobs = [run(w, model, use_metrics, r) for w in sample for r in range(args.repeats)]
            results = await asyncio.gather(*jobs)
            runs = []
            for i, w in enumerate(sample):
                per = [
                    x
                    for x in results[i * args.repeats : (i + 1) * args.repeats]
                    if x and "observed" in x
                ]
                runs.append(
                    {
                        "work": w.original_filename,
                        "runs": per,
                        "consistency": _agreement(per[0], per[1]) if len(per) >= 2 else None,
                    }
                )
            report["configs"][name] = {
                "runs": runs,
                "failures": sum(1 for x in results if not x or "error" in x),
            }
    # 촬영 환경 변화 안정성: 표본 1장을 변형해 설정마다 1회
    w = sample[0]
    async with pipe.sf() as s:
        work = await s.get(AcceptedWork, w.id)
        assert work is not None
        original = pipe.store.get(work.analysis_path or work.original_path)
    prepared = imaging.prepare(perturb(original), max_side=settings.mock_exam_analysis_max_side)
    kv_v = metrics.key_values(metrics.extract(prepared.rgb, prepared.quality)[0])
    keys = [f.key for f in FEATURES]
    variant = prepared.jpeg()

    async def robust(model: str, use_metrics: bool) -> tuple[str, dict[str, Any]]:
        name = f"{model}{'+opencv' if use_metrics else ''}"
        async with gate:
            try:
                parsed, _ = await pipe.ai.call(
                    MockExamAiPurpose.MODEL_COMPARISON,
                    model=model,
                    system=prompts.SAFETY,
                    prompt=prompts.feature_prompt([], kv_v if use_metrics else None),
                    images=[variant],
                    schema=prompts.FEATURE_SCHEMA,
                    parse=lambda d: prompts.parse_features(d, keys),
                    label=f"cmp:{name}:perturbed",
                )
            except (AnalysisError, QuotaExhausted) as exc:
                return name, {"error": getattr(exc, "code", "QUOTA_EXHAUSTED")}
        st = _run_stats(parsed, kv_v)
        base = report["configs"][name]["runs"][0]["runs"]
        return name, {"vs_original": [_agreement(b, st) for b in base]}

    report["robustness"] = dict(
        await asyncio.gather(*(robust(m, u) for m in models for u in (False, True)))
    )
    orig = values_by_work[str(w.id)]
    report["metric_shift_under_perturbation"] = {
        k: round(kv_v[k] - orig[k], 4) for k in sorted(kv_v)
    }
    report["summary"] = summarize(report)
    write_report("model_comparison", report)
    for name, s in report["summary"].items():
        print(f"{name:34} {json.dumps(s, ensure_ascii=False)}")
    print(await spent_line(pipe.ai))


def summarize(report: dict[str, Any]) -> dict[str, Any]:
    """설정별 요약: 반복 일관성(같은 작품), 작품 구분(다른 작품끼리 겹침, 낮을수록 구분 잘함), 관찰 수, 모순,
    촬영 변화 안정성, 응답 시간, 비용(유료 단가 기준 추정)."""
    out = {}
    for name, c in report["configs"].items():
        runs = [x for w in c["runs"] for x in w["runs"]]
        if not runs:
            out[name] = {"error": "no runs"}
            continue
        cons = [w["consistency"]["jaccard_observed"] for w in c["runs"] if w.get("consistency")]
        firsts = [w["runs"][0] for w in c["runs"] if w["runs"]]
        cross = [
            _agreement(a, b)["jaccard_observed"]
            for i, a in enumerate(firsts)
            for b in firsts[i + 1 :]
        ]
        rob = [
            x["jaccard_observed"]
            for x in (report.get("robustness", {}).get(name, {}).get("vs_original") or [])
        ]
        out[name] = {
            "runs": len(runs),
            "failures": c.get("failures", 0),
            "observed_avg": round(statistics.fmean(len(x["observed"]) for x in runs), 2),
            "uncertain_avg": round(statistics.fmean(x["uncertain"] for x in runs), 2),
            "contradictions": sum(len(x["metric_contradictions"]) for x in runs),
            "repeat_consistency": round(statistics.fmean(cons), 3) if cons else None,
            "cross_work_overlap": round(statistics.fmean(cross), 3) if cross else None,
            "perturbation_stability": round(statistics.fmean(rob), 3) if rob else None,
            "evidence_chars_avg": round(statistics.fmean(x["evidence_chars_avg"] for x in runs), 1),
            "latency_s_avg": round(statistics.fmean(x["latency_ms"] for x in runs) / 1000, 1),
            "cost_per_call_usd": round(statistics.fmean(x.get("cost", 0) for x in runs), 4),
        }
    return out


async def _metrics(pipe: AcceptedWorkPipeline, work_id: uuid.UUID) -> dict[str, Any]:
    async with pipe.sf() as s:
        work = await s.get(AcceptedWork, work_id)
        assert work is not None
        m = await pipe.metrics_for(s, work)
        await s.commit()
        return m.metrics or {}


async def cmd_holdout(pipe: AcceptedWorkPipeline, settings: Any, args: argparse.Namespace) -> None:
    """합격작 일부를 기준에서 빼고(메모리 집계) 그 작품을 '학생 작품 자리'에 넣어 비교 피드백을 만든다.
    실제 학생 작품이 아니다. DB의 기준 데이터(전체 합격작)는 바꾸지 않는다."""
    out = []
    for year in args.years:
        async with pipe.sf() as s:
            exam = await pipe.resolve_exam(s, exam_key(args, year))
            candidates = await exam_candidates(s, exam)
            keys = list(BY_KEY) + [c["key"] for c in candidates]
            works = await pipe.work_analyses(s, [exam.id], args.model, keys)
            rows = {str(w.id): w for w in await pipe._works(s, exam.id)}
        if len(works) < args.count + settings.mock_exam_common_min_works:
            print(f"{year}: 표본 부족")
            continue
        held = works[-args.count :]
        base = works[: -args.count]
        feats_c = aggregate.exam_common(
            base,
            keys,
            min_ratio=settings.mock_exam_common_min_ratio,
            min_works=settings.mock_exam_common_min_works,
        )
        labels = {c["key"]: c for c in candidates}
        feats = [
            {
                "key": f.key,
                "label": BY_KEY[f.key].label if f.key in BY_KEY else labels[f.key]["label"],
                "definition": BY_KEY[f.key].definition
                if f.key in BY_KEY
                else labels[f.key]["definition"],
                "ratio": f.ratio,
                "common": f.common,
                "examples": f.evidence[:3],
            }
            for f in feats_c
        ]
        dists = aggregate.metric_distributions(base)
        for h in held:
            work = rows[h.work_id]
            image = pipe.store.get(work.original_path)
            started = time.monotonic()
            try:
                r = await analyze_student_image(
                    pipe.ai,
                    settings,
                    image,
                    exam.id,
                    feats,
                    dists,
                    candidates,
                    label=f"holdout:{year}:{work.original_filename}",
                )
            except AnalysisError as exc:
                print(f"  {year} {work.original_filename}: 실패 {exc.code}")
                continue
            print(
                f"\n=== {year} 홀드아웃 {work.original_filename} (기준 {len(base)}장, {int((time.monotonic() - started) * 1000)}ms) ==="
            )
            for k in ("common_traits", "similarities", "differences", "suggestions"):
                print(f"[{k}] {r['feedback'][k]}")
            out.append(
                {
                    "year": year,
                    "work": work.original_filename,
                    "reference_works": len(base),
                    "comparison": r["comparison"],
                    "feedback": r["feedback"],
                    "latency_ms": r["latency_ms"],
                }
            )
    path = write_report("holdout", out)
    print(f"\n보고서: {path}")
    print(await spent_line(pipe.ai))


async def cmd_run_all(pipe: AcceptedWorkPipeline, settings: Any, args: argparse.Namespace) -> int:
    """무료 할당량에 맞춘 이어서 실행: 후보 탐색 → 작품별 분석(2024→2025) → 모두 끝나면 집계 → 홀드아웃 → 경향.
    각 단계는 캐시되므로 매일 같은 명령을 다시 실행하면 남은 것만 한다. 할당량이 끝나면 QuotaExhausted로 멈춘다."""
    years = args.years or [2024, 2025]
    args.years = years  # 홀드아웃 단계도 같은 학년도 목록을 쓴다
    exams = {}
    for year in years:
        async with pipe.sf() as s:
            exams[year] = await pipe.resolve_exam(s, exam_key(args, year))
    for year in years:
        cands = await pipe.discover(exams[year].id, args.model)
        print(f"{year}: 공통 후보 {[c['label'] for c in cands]}")
    for year in years:
        stats = await pipe.analyze_exam(exams[year].id, args.model)
        print(f"{year}: {stats}")
    # 모든 작품이 끝났는지 (실패가 남았으면 다음 실행에서 다시)
    pending = 0
    async with pipe.sf() as s:
        for year in years:
            works = await pipe._works(s, exams[year].id)
            pending += sum(1 for w in works if w.analysis_status != AnalysisRunStatus.SUCCEEDED)
    if pending:
        print(f"아직 분석되지 않은 작품 {pending}장 → 다음 실행에서 이어서")
        return 5
    for year in years:
        feats = await pipe.aggregate_exam(exams[year].id, args.model)
        write_report(f"exam_{year}", [f.__dict__ for f in feats])
        print(f"{year}: 공통 특징 {[f.key for f in feats if f.common]}")
    if not (REPORTS / "holdout.json").exists() or args.redo_holdout:
        await cmd_holdout(pipe, settings, args)
    result = await pipe.build_trend(
        args.university,
        args.unit,
        args.model,
        args.trend_model,
        basis=args.basis,
        publish=args.publish,
    )
    write_report("trend", result)
    print(json.dumps(result["summary"], ensure_ascii=False))
    print("완료")
    return 0


async def cmd_status(pipe: AcceptedWorkPipeline, args: argparse.Namespace) -> None:
    async with pipe.sf() as s:
        works = (
            (await s.execute(select(AcceptedWork).order_by(AcceptedWork.original_filename)))
            .scalars()
            .all()
        )
        for w in works:
            print(
                f"{w.original_filename:16} {w.status.value:8} {w.rights_status.value:11} {w.analysis_status.value:10} {w.analysis_error or ''} {w.exclusion_reason or ''}"
            )
        calls = (await s.execute(select(MockExamAiCall))).scalars().all()
    total = sum((c.estimated_cost_usd for c in calls), Decimal(0))
    print(
        f"외부 AI 호출 {len(calls)}회, 입력 {sum(c.input_tokens for c in calls)} / 출력 {sum(c.output_tokens for c in calls)} 토큰, 추정 US${total:.4f}"
    )


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--university", default="konkuk")
    parser.add_argument("--unit", default=DEFAULT_UNIT)
    parser.add_argument("--track", default="EARLY")
    parser.add_argument("--title", default="수시 공통 실기")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("models")
    p = sub.add_parser("quota")
    p.add_argument("--models", default=None, help="쉼표 구분 (기본: 주요 Flash·Flash-Lite·Pro)")
    p = sub.add_parser("register")
    p.add_argument("manifest", type=Path)
    for name in ("metrics", "analyze", "aggregate", "holdout"):
        p = sub.add_parser(name)
        p.add_argument("--year", type=int, action="append", dest="years", required=True)
        if name != "metrics":
            p.add_argument("--model", required=True)
        if name == "analyze":
            p.add_argument("--discover-model", default=None)
            p.add_argument("--limit", type=int, default=None)
            p.add_argument("--no-retry-failed", action="store_true")
        if name == "holdout":
            p.add_argument("--count", type=int, default=2)
    p = sub.add_parser("compare-models")
    p.add_argument("--models", required=True)
    p.add_argument("--year", type=int, action="append", dest="years", default=None)
    p.add_argument("--sample", type=int, default=2, help="학년도당 표본 수")
    p.add_argument("--repeats", type=int, default=2)
    p.add_argument("--reuse", default=None, help="이전 보고서에서 재사용할 설정 이름 (쉼표)")
    p = sub.add_parser("trend")
    p.add_argument("--model", required=True)
    p.add_argument("--trend-model", required=True)
    p.add_argument("--publish", action="store_true")
    p.add_argument("--basis", default="건국대학교 글로컬캠퍼스 2024·2025학년도 수시 합격작")
    p = sub.add_parser("run-all", help="무료 할당량에 맞춰 남은 단계를 이어서 실행")
    p.add_argument("--year", type=int, action="append", dest="years", default=None)
    p.add_argument("--model", required=True)
    p.add_argument("--trend-model", required=True)
    p.add_argument("--count", type=int, default=2, help="홀드아웃 작품 수 (학년도별)")
    p.add_argument("--publish", action="store_true")
    p.add_argument("--redo-holdout", action="store_true")
    p.add_argument("--basis", default="건국대학교 글로컬캠퍼스 2024·2025학년도 수시 합격작")
    sub.add_parser("status")
    args = parser.parse_args()
    if getattr(args, "years", None) is None and args.cmd == "compare-models":
        args.years = [2024, 2025]
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    settings = get_settings()
    print(f"분석 공급자: {settings.mock_exam_provider}")
    if settings.mock_exam_provider == "gemini" and settings.mock_exam_gemini_tier == "free":
        print(
            "Gemini 무료 등급: free_tier_allowed 합격작만 보내고, 할당량이 끝나면 멈춘다 (비용 기록 0)."
        )
    if settings.is_deployed:
        print("운영·스테이징 환경에서는 실행하지 않는다 (APP_ENV 확인)", file=sys.stderr)
        return 2
    database = create_database(settings)
    if database is None:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 2
    vision = build_vision(settings) if settings.mock_exam_provider_configured else None
    pipe = AcceptedWorkPipeline(
        database.session_factory, settings, PrivateStore(settings.mock_exam_private_dir), vision
    )
    try:
        if args.cmd == "models":
            await cmd_models(settings, args)
        elif args.cmd == "quota":
            await cmd_quota(settings, args)
        elif args.cmd == "register":
            stats = await pipe.register(
                json.loads(args.manifest.read_text(encoding="utf-8")), args.manifest.parent
            )
            print(stats)
        elif args.cmd == "metrics":
            for year in args.years:
                async with pipe.sf() as s:
                    exam = await pipe.resolve_exam(s, exam_key(args, year))
                started = time.monotonic()
                n = await pipe.run_metrics(exam.id)
                print(f"{year}: OpenCV 지표 {n}장, {time.monotonic() - started:.1f}s")
        elif args.cmd == "analyze":
            for year in args.years:
                async with pipe.sf() as s:
                    exam = await pipe.resolve_exam(s, exam_key(args, year))
                cands = await pipe.discover(exam.id, args.discover_model or args.model)
                print(f"{year}: 공통 후보 {[c['label'] for c in cands]}")
                stats = await pipe.analyze_exam(
                    exam.id, args.model, retry_failed=not args.no_retry_failed, limit=args.limit
                )
                print(f"{year}: {stats}")
                print(await spent_line(pipe.ai))
        elif args.cmd == "aggregate":
            for year in args.years:
                async with pipe.sf() as s:
                    exam = await pipe.resolve_exam(s, exam_key(args, year))
                feats = await pipe.aggregate_exam(exam.id, args.model)
                common = [f for f in feats if f.common]
                print(f"{year}: 유효 {feats[0].valid}장, 공통 특징 {len(common)}개")
                for f in feats:
                    print(
                        f"  {'★' if f.common else ' '} {f.key:36} {f.observed}/{f.valid} (불확실 {f.uncertain})"
                    )
                write_report(f"exam_{year}", [f.__dict__ for f in feats])
        elif args.cmd == "compare-models":
            await cmd_compare(pipe, settings, args)
        elif args.cmd == "holdout":
            await cmd_holdout(pipe, settings, args)
        elif args.cmd == "trend":
            result = await pipe.build_trend(
                args.university,
                args.unit,
                args.model,
                args.trend_model,
                basis=args.basis,
                publish=args.publish,
            )
            write_report("trend", result)
            print(json.dumps(result["summary"], ensure_ascii=False))
            print(f"두 학년도 공통: {[e['key'] for e in result['stats']['both']]}")
            print(
                f"학년도별만: { {y: [e['key'] for e in v] for y, v in result['stats']['year_only'].items()} }"
            )
        elif args.cmd == "status":
            await cmd_status(pipe, args)
        elif args.cmd == "run-all":
            return await cmd_run_all(pipe, settings, args)
    except QuotaExhausted as exc:
        print(
            f"무료 할당량 소진으로 멈췄다: {exc.model} {exc.quota_id} (다시 시도 가능: {exc.retry_after}s 후). "
            "유료 호출로 바꾸지 않는다. 분석된 작품은 저장됐으니 같은 명령을 다시 실행하면 이어서 진행한다 "
            "(하루 한도는 태평양 시간 자정 = 한국 17시에 초기화).",
            file=sys.stderr,
        )
        return 4
    except BudgetExceeded:
        print("예산 상한에 닿아 멈췄다 (MOCK_EXAM_BUDGET_USD)", file=sys.stderr)
        return 3
    except AnalysisError as exc:
        print(f"분석 오류: {exc.code} {exc}", file=sys.stderr)
        return 1
    finally:
        await database.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

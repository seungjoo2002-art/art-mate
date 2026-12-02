# v1.2 AI 작품 첨삭 구현 계획 (Claude Vision)

상태: **계획 (승인 대기)**. 코드·운영 DB·배포 변경 없음. 기반 설계는 [ai-comparison-v1.2-design.md](ai-comparison-v1.2-design.md) (v1.1에서 고정한 입력 구조 `comparison-input-v1`).

## 0. 한 줄 요약

학생이 작품 상세에서 "AI 첨삭 받기"를 누르면, 서버가 v1.1 데이터(원본 사진·단계 사진·시험 조건·표현 의도)로 **고정 입력**을 만들어 작업 큐에 넣고, Worker가 Claude Vision으로 분석해 **검증된 구조화 결과**를 새 표 `artwork_ai_reviews`에 저장한다. 기존 작품·사진·첨삭·성장 분석 데이터는 읽기만 한다.

## 1. 현재 구조에서 재사용하는 것

| 기존 구성 | 위치 | v1.2에서의 쓰임 |
| --- | --- | --- |
| 비교 입력 `ComparisonInput` (순수 함수) | `app/services/comparison_input.py`, `app/schemas/comparison.py` | 분석 입력 스냅샷. 의도 규칙 상수(`INTENT_*_RULE`)를 프롬프트에 그대로 사용 |
| 원본 사진 / 단계·사진 | `artwork_reference_photos`, `artwork_stages`, `artwork_photos` | ACTIVE 사진만 읽기 |
| DB 작업 큐 + lease + 재시도 | `ai_processing_jobs`, `app/worker/runner.py` | 새 작업 유형 `ARTWORK_REVIEW` 핸들러 추가 |
| Worker 실행 | GitHub Actions `stt-worker.yml` (cron 15분 + 요청 시 workflow_dispatch) | 같은 Worker에서 처리. `ANTHROPIC_API_KEY` secret 추가 |
| 외부 AI 동의·연령 정책 | `ai_processing_consents`, `ai_consent_policy.py` (제공자·목적별 동의, 만 14세 미만 차단, 보호자 확인) | 새 목적 `ARTWORK_REVIEW` × 새 제공자 `ANTHROPIC` |
| 운영자 확인 게이트 | `AI_PROVIDER_TERMS_CONFIRMED`, `ai_terms_blocked` | 같은 방식의 `ANTHROPIC_TERMS_CONFIRMED` |
| 사용자별 일일 한도 | `ai_limits.check_summary_quota` | 같은 방식의 `check_review_quota` |
| 이미지 검사 | `app/services/images.py` (`inspect_image`, Pillow) | 다운로드 후 형식·크기 재확인 |
| 오류 코드 체계 | `LlmError(code, retryable, called)` | Claude 오류를 같은 코드로 매핑 |

새로 만드는 것: Claude 클라이언트, 단계별 루브릭·프롬프트, 결과 스키마 v2·검증기, `artwork_ai_reviews` 표, API 5개, 학생 화면.

## 2. AI 분석 아키텍처

```text
[학생] 작품 상세 → "이 단계 AI 첨삭 받기"
   │ POST /artworks/{id}/ai-reviews  {stage_id, focus?}
   ▼
[API] 소유자·기능 켜짐·동의·연령·일일 한도·월 예산·입력 준비 확인
   │  ComparisonInput 스냅샷 + 이미지 선택 + input_hash 계산
   │  같은 입력의 READY 결과가 있으면 그대로 반환 (중복 과금 방지)
   │  artwork_ai_reviews(PENDING) + ai_processing_jobs(ARTWORK_REVIEW) 생성
   │  사진별 짧은 만료 Signed URL은 작업 params에만 (응답·로그에 없음)
   ▼
[Worker] 작업 lease → 이미지 다운로드 → 검사·EXIF 제거·회전 보정·축소(≤1.15MP JPEG)
   │  프롬프트 조립: 시스템(고정, 캐시) → 원본 사진(캐시) → 단계 사진 + 조건·의도
   │  Claude Messages API (Structured Outputs, 적응형 사고)
   ▼
[검증] 스키마 → 사진 ID가 입력에 있는지 → 단계 루브릭 밖 항목 제거 → 금지 표현(점수·합격 등)
   │  실패 시 1회 재요청 → 그래도 실패면 FAILED (학생은 재시도 가능)
   ▼
artwork_ai_reviews(READY, result JSON, 토큰·비용)  →  학생 화면 폴링(5초)
```

### 2.1 모델·호출 설정

| 항목 | 값 | 이유 |
| --- | --- | --- |
| SDK | 공식 `anthropic` Python SDK (`AsyncAnthropic`) | 기존 OpenAI·Gemini는 httpx 직접 호출이지만, Claude는 공식 SDK를 쓴다. 테스트는 `http_client=httpx.AsyncClient(transport=MockTransport)`로 기존처럼 모킹 |
| 모델 | `claude-opus-5-5` (설정 `ANTHROPIC_MODEL`) | 기본값. 바꾸는 것은 품질 평가(§7) 결과를 보고 운영자가 결정 |
| 사고 | `thinking: {type: "adaptive"}`, `output_config.effort: "medium"` (설정) | 형태·비례 비교는 추론이 필요. effort는 평가로 조정 |
| 출력 | Structured Outputs (`output_config.format` = 결과 스키마 v2의 JSON Schema) + 서버 Pydantic 재검증 | 형식 오류를 원천 차단하고, 의미 검증은 서버가 한다 |
| `max_tokens` | 16000 (비스트리밍) | 결과가 잘리지 않게. `stop_reason=max_tokens`면 실패로 처리 |
| 거절 | `stop_reason == "refusal"` 처리 + 서버측 fallback(`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`) 기본 사용 | 학생 작품 사진이 안전 분류기에 잘못 걸려도 다른 모델로 이어서 처리. 원하지 않으면 끌 수 있음 |
| 이미지 전달 | base64 (Storage URL을 외부에 넘기지 않음) | 비공개 버킷 유지. 메타데이터(GPS 등) 제거 |
| 프롬프트 캐싱 | 시스템 프롬프트·루브릭 뒤, 원본 사진 뒤에 `cache_control` | 같은 작품의 다른 단계를 이어서 분석할 때 원본 사진 토큰 재사용 |
| 타임아웃·재시도 | SDK 자동 재시도 2회 + 작업 재시도(`max_attempts` 3, 429는 `retry-after` 따라 `run_after` 연기) | 기존 큐 방식 유지 |

### 2.2 입력 이미지 선택

| 경로 | 이미지 | 최대 |
| --- | --- | --- |
| 원본 있음 (`WITH_REFERENCE`) | 원본 ACTIVE 전부 + 대상 단계 대표 사진 (+ 같은 단계 최신 사진 1장) | 원본 5 + 작품 2 = 7장 |
| 원본 없음 (`NO_REFERENCE`) | 대상 단계 대표 사진 (+ 최신 1장) | 2장 |

이미지마다 라벨을 붙인다: `[원본 1/3 · id=…]`, `[작품 · 2단계 채색 · 대표 · id=…]`. 모델은 이 ID로만 근거를 댄다.

### 2.3 단계별 첨삭 기준 (루브릭)

단계는 학생이 이름을 정하므로(1~10개) 이렇게 루브릭을 고른다: 요청의 `focus` → 단계 이름 키워드(스케치·채색·완성 등) → 위치(첫 단계 = 스케치, 마지막 = 완성, 그 사이 = 채색). 학생이 화면에서 바꿀 수 있다.

| 루브릭 | 보는 항목 | 판단하지 않는 항목 (→ "이번 단계에서는 보지 않음") |
| --- | --- | --- |
| 스케치 | 구도·배치, 형태, 비례, 원근, 제시물 특징 반영, 큰 명암 계획 | 색채, 질감, 마무리 |
| 채색 | 명암 단계, 빛과 그림자 방향 일관성, 색채(고유색·환경색), 형태 유지, 질감 시작 | 마무리 디테일 |
| 완성 | 전체 완성도, 강조·초점, 질감, 마무리, 형태·명암·색채 종합, 주제·제시물 조건 반영 | 사진으로 확인 불가한 조건(화지 규격, 시간) |

### 2.4 분석 원칙 (시스템 프롬프트에 고정, 서버 검증으로 강제)

1. **의도 존중**: 학생이 밝힌 표현 방식(확대·회전·반복·절단·왜곡·재배치)과 일치하는 변형은 오류로 보지 않는다. 그 의도가 화면에서 잘 전달되는지는 평가한다. 의도를 밝히지 않았으면 원본과 다른 점을 단정하지 않고 "의도 확인 필요"로 남긴다 (v1.1 규칙 상수 그대로).
2. **보이는 것만**: 모든 지적에 근거 사진 ID와 위치를 붙인다. 사진이 흐리거나 잘리거나 반사가 있으면 "판단 불가 + 이유"로 남기고 추측하지 않는다.
3. **점수 없음**: 점수·등급·합격 가능성·순위를 만들지 않는다 (스키마에 필드 없음 + 금지 표현 검사).
4. **바로 고칠 수 있게**: 지적마다 "관찰 → 근거 → 수정 방법"과 우선순위. 수정 방법은 도구·순서 수준으로 구체적으로.
5. **강사 첨삭 데이터 미사용**: 다른 학생·강사의 첨삭을 검색·예시(RAG)로 넣지 않는다. v1.2 입력에는 이 작품의 강사 첨삭도 넣지 않는다.

## 3. 결과 스키마 v2 (`artwork-review-v1`)

v1.1 설계의 `ComparisonResultDraft`를 다음처럼 확장한다 (항목 추가: 빛과 그림자, 제시물 특징 반영 / 위치·우선순위·판단 불가 추가).

```text
ArtworkReviewResult
├─ schema_version: "artwork-review-v1"
├─ mode: WITH_REFERENCE | NO_REFERENCE
├─ rubric: SKETCH | COLORING | FINISH
├─ summary: 2~3문장 (칭찬 1 + 가장 중요한 개선 1)
├─ priorities[]: 최대 3개 finding id (먼저 고칠 순서)
├─ findings[] (최대 10)
│   ├─ id, aspect: COMPOSITION | FORM | PROPORTION | VALUE(명암) | LIGHT_SHADOW | COLOR
│   │              | TEXTURE | PERSPECTIVE | SUBJECT_FIDELITY(제시물 특징) | FINISH
│   ├─ kind: STRENGTH | IMPROVEMENT
│   ├─ priority: HIGH | MEDIUM | LOW (IMPROVEMENT만)
│   ├─ location: {photo_id, region: 3×3 격자(TOP_LEFT…BOTTOM_RIGHT, WHOLE), description}
│   ├─ observation (보이는 사실) · rationale (원본과 비교한 근거) · suggestion (수정 방법)
│   ├─ intent_relation: MATCHES_INTENT | WEAKENS_INTENT | UNRELATED | NOT_PROVIDED
│   ├─ confidence: HIGH | MEDIUM | LOW
│   └─ evidence_photo_ids[]
├─ not_assessed[]: {aspect, reason: STAGE_NOT_APPLICABLE | IMAGE_QUALITY | NO_REFERENCE | NOT_VISIBLE, note}
├─ needs_confirmation[]: 의도 확인 질문 (예: "사과를 일부러 잘랐나요?")
├─ image_quality_notes[]
└─ next_steps[]: 다음 작업 때 할 일 최대 3개
```

서버 검증(Structured Outputs 통과 후): ① 사진 ID가 입력에 있음 ② 루브릭 밖 aspect의 IMPROVEMENT는 `not_assessed`로 옮김 ③ `NO_REFERENCE`에서 SUBJECT_FIDELITY는 판단 불가 처리 ④ priorities가 IMPROVEMENT를 가리킴 ⑤ 금지 표현(점수, 몇 점, 합격, 불합격, 등급, 상위 %) 포함 시 재요청 1회 ⑥ 길이 제한.

## 4. DB 변경 (migration 0017, 추가만 → 이전 코드와 호환)

| 변경 | 내용 |
| --- | --- |
| `ai_processing_jobs.job_type` CHECK | `ARTWORK_REVIEW` 추가. CHECK `job_type <> 'ARTWORK_REVIEW' OR artwork_id IS NOT NULL`. 중복 방지는 기존 `dedupe_key` 부분 유니크 인덱스 사용 (`review:{artwork}:{stage}`) |
| `ai_processing_consents.provider` / `purpose` CHECK | `ANTHROPIC`, `ARTWORK_REVIEW` 추가 |
| 새 표 `artwork_ai_reviews` (RLS 켬, 정책 없음 = Data API 차단) | 아래 |

```text
artwork_ai_reviews
  id uuid PK, created_at, updated_at
  artwork_id, owner_id  → FK (artworks.id, owner_id) ON DELETE CASCADE
  stage_id → artwork_stages ON DELETE SET NULL
  job_id → ai_processing_jobs ON DELETE SET NULL
  status: PENDING | READY | FAILED | CANCELLED
  mode: WITH_REFERENCE | NO_REFERENCE,  rubric: SKETCH | COLORING | FINISH
  input_snapshot jsonb   (ComparisonInput + 선택한 사진 id·sha256, URL 없음)
  input_hash varchar(64) (같은 입력 재분석 방지)
  result jsonb NULL      (검증 통과한 artwork-review-v1)
  schema_version, prompt_version, model_name
  input_tokens, output_tokens, cache_read_tokens, cost_usd numeric(10,4)
  error_code varchar(50) NULL
  student_rating: HELPFUL | NOT_HELPFUL NULL, rated_at
  hidden_at NULL        (학생이 숨김. 삭제하지 않음)
  인덱스: (artwork_id, created_at desc), (owner_id, created_at) 월 예산·일일 한도 계산용,
          부분 유니크 (artwork_id, input_hash) WHERE status = 'READY' AND hidden_at IS NULL
```

기존 표의 데이터·열은 바꾸지 않는다. 작품 삭제(소프트) 시 리뷰는 화면에서 사라지고(작품 조회가 404), 작품 행 영구 삭제 시 CASCADE.

운영 반영: v1.1에서 정한 절차대로 **백업 → 0017 적용(사전·사후 점검) → `check_db_revision` → 병합·배포**.

## 5. API

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| POST | `/artworks/{id}/ai-reviews` | 요청. `{stage_id, focus?: SKETCH\|COLORING\|FINISH, regenerate?: bool}` → 202 `{review}`. 같은 입력의 READY 결과가 있으면 200으로 그 결과 (regenerate=true면 하루 1회까지 새로) |
| GET | `/artworks/{id}/ai-reviews` | 목록 (숨김 제외, 최신순, 단계별) |
| GET | `/artworks/{id}/ai-reviews/{rid}` | 상세 (폴링용, status·result) |
| POST | `/artworks/{id}/ai-reviews/{rid}/retry` | FAILED 재시도 (한도에 포함) |
| PATCH | `/artworks/{id}/ai-reviews/{rid}` | `{student_rating?, hidden?}` 도움됨/아님, 숨김 |
| GET | `/meta/ai-features` (기존) | `artwork_review` 사용 가능 여부·오늘 남은 횟수 |
| 기존 동의 API | `/ai-consents…` | purpose에 `ARTWORK_REVIEW` 허용 |

오류 응답: 동의 없음 403 `AI_CONSENT_REQUIRED`, 미성년 정책 403 `AI_AGE_RESTRICTED`, 일일 한도 429 `AI_REVIEW_DAILY_LIMIT`, 월 예산 소진 503 `AI_REVIEW_BUDGET_EXHAUSTED`, 사진 없음 422 `ARTWORK_PHOTO_REQUIRED`, 다른 사람 작품 404.

## 6. 비용·제한

**호출 1회 추정** (`claude-opus-5-5`, 입력 $4 / 출력 $20 per 1M 토큰. 이미지 1장 ≈ 1,500 토큰 이하로 축소)

| 구성 | 토큰 | 비용 |
| --- | --- | --- |
| 입력: 시스템·루브릭 ~3k + 이미지 최대 7장 ~10k + 조건·의도 ~1k | ~14k | ~$0.056 |
| 출력: 결과 JSON ~3k + 사고 ~3–6k | ~6–9k | ~$0.12–0.18 |
| **합계** | | **~$0.18–0.24 (약 250–350원)** |

원본 없는 경로는 이미지 2장이라 ~$0.13. 같은 작품의 다음 단계 분석은 원본 사진이 캐시되면 입력이 더 싸다. **실제 값은 §7 평가에서 측정해 확정**한다.

**제한 (설정값)**

| 설정 | 기본 | 효과 |
| --- | --- | --- |
| `AI_REVIEW_ENABLED` | false | 기능 스위치 (꺼지면 요청 버튼 숨김·API 503) |
| `ANTHROPIC_TERMS_CONFIRMED` | false | 운영자가 약관·미성년·국외 이전 검토 후 켬. 꺼져 있으면 배포 환경에서 외부 전송 안 함 |
| `AI_REVIEW_DAILY_LIMIT` | 3 / 학생 / 일 | 재시도 포함 |
| `AI_REVIEW_MONTHLY_BUDGET_USD` | 30 | `artwork_ai_reviews.cost_usd` 월 합계가 넘으면 새 요청 거절 |
| Anthropic Console 월 지출 한도 | 운영자 설정 | 서버 계산이 틀려도 막히는 최종 안전장치 |
| `AI_REVIEW_MAX_IMAGES` / `AI_REVIEW_IMAGE_MAX_PIXELS` | 7 / 1,150,000 | 토큰 상한 |

예: 활동 학생 30명 × 주 5회 ≈ 월 600회 ≈ $110–145. 예산이 30달러면 월 ~150회에서 멈춘다 → 출시 전 예산을 정해야 한다.

## 7. 품질 평가 (실제 API, 비용 승인 후)

출시 전 20–30개 작품으로 평가 세트를 만든다 (사용 허락된 작품만).

- 의도적 변형(회전·절단·반복 등)을 밝힌 작품 → 그 변형을 오류로 지적하지 않는가
- 의도를 안 밝힌 같은 작품 → 단정하지 않고 "확인 필요"로 남기는가
- 흐린·잘린·반사 사진 → 판단 불가로 남기는가 (지어내지 않는가)
- 스케치 단계 → 색채 지적이 없는가
- 위치(격자)·근거 사진 ID가 실제와 맞는가 (사람이 표시)
- 금지 표현 0건, 결과 형식 오류 0건
- 1회 비용·소요 시간 실측

예상 비용 ~$5–10 (30건 × 1–2회). effort(`medium`/`high`) 비교도 여기서 한다.

## 8. 학생 화면

작품 상세의 v1.1 비교 화면(원본 ↔ 내 작품) **바로 아래**에 "AI 첨삭" 카드를 둔다. 강사 첨삭 타임라인과는 분리하고, 배지로 "AI"를 표시한다.

```text
┌ AI 첨삭 ─────────────────────── [스케치 ▾] ┐
│ (상태별)                                     │
│  · 사용 전: "원본과 내 작품을 비교해 고칠 점을 알려 드려요"  [AI 첨삭 받기] 오늘 2회 남음 │
│  · 동의 필요: 동의 화면 (사진이 Anthropic으로 전송됨, 보관·학습 안 함 안내)            │
│  · 분석 중: 진행 표시 "보통 1~3분" (5초마다 확인, 화면을 나가도 계속)                  │
│  · 실패: "분석하지 못했어요" [다시 시도]                                              │
├─────────────────────────────────────────────┤
│ 요약  "구도는 안정적이에요. 왼쪽 사과가 원본보다 작아 비례가 어긋나요."               │
│ ① 먼저 고칠 점  [비례] HIGH   📍왼쪽 아래                                           │
│    관찰 · 근거(원본 2와 비교) · 수정 방법      ← 누르면 작품 사진에 3×3 격자 표시   │
│ ② … ③ …                                                                           │
│ 잘한 점 (접기)                                                                     │
│ 확인이 필요해요  "사과를 일부러 기울였나요?" → [표현 의도 수정]                       │
│ 이번에 보지 않은 항목 (접기): 색채 — 스케치 단계라서                                  │
│ 사진 품질: 오른쪽 위 반사로 명암 판단 어려움                                          │
│ 다음 작업 때: 1… 2… 3…                                                             │
│ ℹ AI 참고 의견이에요. 점수가 아니며, 선생님 첨삭이 우선이에요.  [도움됐어요][아니에요] │
└─────────────────────────────────────────────┘
```

- 모바일 우선. 지적 카드는 한 번에 하나씩 펼친다.
- 원본이 없으면 "원본 없이 분석했어요 — 원본을 올리면 제시물과 비교해 드려요" 안내 + 원본 추가 버튼.
- 같은 단계에 결과가 여러 개면 최신 1개만 펼치고 이전 결과는 "이전 분석" 목록으로.

## 9. 기존 기능과의 분리

| 기존 기능 | v1.2 영향 |
| --- | --- |
| STT·녹음 첨삭·AI 요약 (`feedback_*`) | 없음. 별도 표·작업 유형 |
| 성장 분석 (9개 태그) | v1.2 결과는 **넣지 않는다** (AI가 만든 판단이 학생 성장 기록을 오염시키지 않게). 연결은 이후 버전에서 별도 결정 |
| 커뮤니티 공유 | AI 첨삭 결과는 공유 대상이 아님 |
| 데이터셋 동의 (`dataset_consents`) | v1.2는 학습용 데이터를 만들거나 쓰지 않는다 |

## 10. 개발 순서 (각 단계 끝에 테스트 통과, 운영 반영은 마지막에 별도 승인)

| # | 작업 | 산출물 | 테스트 |
| --- | --- | --- | --- |
| 1 | 결과 스키마 v2·검증기·루브릭 선택·프롬프트 조립 (순수 함수) | `schemas/ai_review.py`, `services/ai_review_prompt.py`, `services/ai_review_validate.py` | 단위 (금지 표현, 루브릭 밖 항목, ID 검증, 프롬프트 스냅샷) |
| 2 | 이미지 준비 (다운로드·검사·EXIF 제거·축소) + Claude 클라이언트·오류 매핑 | `services/ai_review_images.py`, `integrations/ai/anthropic_vision.py`, `pyproject`에 `anthropic` | MockTransport로 429·5xx·refusal·max_tokens·잘못된 JSON |
| 3 | migration 0017 + 모델 | `alembic/versions/…_0017_…`, `models/ai_review.py`, enum | 로컬 DB: 업·다운그레이드, 제약, 0016→0017 기존 데이터 보존 |
| 4 | API + 동의·연령·한도·예산·중복 | `endpoints/ai_reviews.py`, `services/ai_reviews.py`, 설정 | 권한(타인 404), 동의 없음, 한도·예산, 중복 입력 재사용 |
| 5 | Worker 핸들러 + Actions 설정 | `worker/runner.py`, `stt-worker.yml`에 secret | 가짜 Claude로 성공·재시도·실패·취소 |
| 6 | 학생 화면 | `features/artworks/components/AiReview*.jsx`, API 함수 | 컴포넌트 테스트 (상태 6종, 결과 렌더링) |
| 7 | 로컬 전체 스택 E2E (가짜 Claude) | `e2e/local_ai_review_flow.py` | 모바일·데스크톱 |
| 8 | 품질 평가 (실제 API, **비용 승인 필요**) | 평가 세트·결과표 | §7 |
| 9 | 운영 반영 (**별도 승인**) | 백업 → 0017 → 배포(기능 꺼짐) → 운영자 확인 → 테스트 계정만 켜기 → 공개 | `/health/db`, 읽기 전용 스모크 |

## 11. 결정이 필요한 것

1. **모델**: 기본 `claude-opus-5-5`로 계획. 다른 모델을 원하면 지정 (평가에서 비교 가능).
2. **한도·예산**: 학생당 일일 3회, 월 $30 — 운영 규모에 맞게 조정.
3. **미성년자 정책**: 기존 OpenAI 기준과 같게 (만 14세 미만 차단, 14–17세는 운영자 허용 플래그). Anthropic 이용 약관의 미성년 대상 서비스 조건과 국외 이전 고지는 **법률·약관 검토 후** `ANTHROPIC_TERMS_CONFIRMED`를 켠다.
4. **성장 분석 연결**: v1.2에서는 연결하지 않음 (권장).
5. **거절 시 fallback**: 서버측 fallback 기본 사용 (원하지 않으면 끔).

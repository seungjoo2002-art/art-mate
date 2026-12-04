# ART MATE 운영 핸드북 (v1.6.3, 2026-12-03 기준)

개발을 잠시 멈추며 남기는 **현재 상태의 단일 문서**다. 세부 설계·이력은 버전별 문서(아래 §15)에 있고, 여기서는 운영·재개에
필요한 것만 정리한다. 비밀값(키·비밀번호·DB 주소)은 이 문서에 적지 않는다.

## 1. 서비스 기능

| 영역 | 기능 | AI 사용 |
| --- | --- | --- |
| 회원 | 가입(만 14세 이상 확인)·로그인(Supabase Auth)·마이페이지·실기 유형·학습 목표 | — |
| 작품 | 작품 등록, 단계별(스케치·중간·완성·사용자 정의) 여러 장 사진, 원본 제시물 사진, 상세, 삭제(관련 AI 작업 취소), 아카이브·성장 아카이브 | — |
| 피드백 | 글 첨삭, 음성 녹음·재생, 서버 STT(faster-whisper, 외부 전송 없음)·기기 STT, AI 첨삭 정리(요약·분류·보정) | OpenAI |
| AI 수정본 | 첨삭 개선사항을 반영한 수정 예시 이미지, 원본 보존, 원본↔수정본 비교 슬라이더, 개선사항 표시, 완료 알림 | OpenAI 이미지 |
| 성장 | 통계·규칙 기반 성장 분석, 반복 약점, 오늘의 브리핑, AI 성장 설명, AI 맞춤 연습 과제 | OpenAI (설명·과제) |
| 실기 모의고사 | 9개 대학(가나다순, 건국대만 응시 가능), 학년도·학과·수시/정시·공통 실기고사, 시험 타이머(일시정지·재개), 단계별 사진, 최종 제출, 합격작 공통 특징·공통점·차이점·개선 방향(글), 대학별 경향, 아카이브 연동, 완료 알림 | OpenAI 멀티모달 |
| 커뮤니티 | 작품 공유(동의)·게시물·댓글·좋아요·북마크·신고(커뮤니티 신고는 유지) | — |
| 기타 | 앱 알림, 개인정보 처리방침·AI 처리 안내(`/policy`), 기능별 AI 동의·철회(마이페이지 > 설정) | — |

## 2. 아키텍처

```
Vercel (React/Vite, https://art-mate-two.vercel.app)
   │  HTTPS (Supabase Auth 토큰)
Render 무료 (FastAPI, https://art-mate-dwc9.onrender.com) ── 작업 큐(ai_processing_jobs)에 넣고 workflow_dispatch
   │                                                          │
Supabase (PostgreSQL 서울 ap-northeast-2·Auth·Storage) ◀── GitHub Actions Worker (stt-worker.yml)
                                                              faster-whisper STT, OpenAI 호출, Moderation
```

- API 서버는 외부 AI 키를 갖지 않는다(키는 GitHub Actions Secret에만). AI 요청은 큐에 넣고 **즉시 Worker 실행 요청**,
  Worker는 3줄 동시 처리(STT는 하나씩)·정기 정리는 작업 뒤. 상태 조회 때 오래 대기한 작업은 다시 요청한다.
- 실기 모의고사 비교 1건 약 60초(OpenAI 응답 약 45초) + Worker 기동 → 운영 측정 73~80초 (동시 2건).
- `MOCK_EXAM_INLINE_ON_API`(API 서버에서 바로 처리)는 코드만 있고 **꺼 둔다** (무료 구조 유지 결정).

## 3. 실행

```bash
# 백엔드 (Python 3.12, uv)
cd backend && uv sync && cp .env.example .env   # 값 채우기 (DATABASE_URL은 개발 DB)
uv run alembic upgrade head
uv run uvicorn app.main:app --reload            # http://localhost:8000/docs
uv run python -m app.worker --once              # 로컬 Worker 1회

# 테스트 (로컬 PostgreSQL 필요, TEST_DATABASE_URL 없으면 DB 테스트는 skip)
TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/artmate_test uv run pytest
uv run ruff check . && uv run ruff format --check .

# 프론트엔드 (Node 22)
cd frontend && npm ci && npm run dev            # .env.local: VITE_API_BASE_URL, VITE_SUPABASE_URL, VITE_SUPABASE_ANON_KEY
npm test && npm run lint && npm run build       # JavaScript 프로젝트 (TypeScript 검사 없음)
```

E2E(로컬 전체 스택·운영 점검)는 [e2e/README.md](../e2e/README.md).

## 4. 운영 환경변수

API 서버(Render)와 Worker(GitHub Actions `vars`·`secrets`)는 **동의·연령 관련 값이 같아야** 한다. 비우면 코드 기본값.

| 이름 | 어디 | 운영 값 | 의미 |
| --- | --- | --- | --- |
| `APP_ENV` | 둘 다 | production | 배포 환경 (Gemini 차단·운영자 확인 요구) |
| `DATABASE_URL` / `WORKER_DATABASE_URL` | Render / secret | (비밀) | Supabase Session pooler |
| `SUPABASE_URL`·`SUPABASE_ANON_KEY` | Render | (비밀 아님·값 생략) | 인증·Storage |
| `CORS_ORIGINS` | Render | Vercel 주소 | |
| `WORKER_DISPATCH_TOKEN` | Render | (비밀) | Actions 실행 요청용 fine-grained PAT |
| `OPENAI_API_KEY` | secret | (비밀) | Worker만 |
| `OPENAI_MODEL` | var | gpt-6-luna | 첨삭 정리·성장 글 |
| `AI_PROVIDER`·`MOCK_EXAM_PROVIDER` | 둘 다 | openai | Gemini는 운영 금지 (코드가 막음) |
| `AI_PROVIDER_TERMS_CONFIRMED` | 둘 다 | true | 운영자 약관 검토 확인 |
| `AI_SUMMARY_ENABLED` | 둘 다 | true | AI 첨삭 정리 |
| `GROWTH_AI_ENABLED` | 둘 다 | true | AI 성장 설명·맞춤 과제 |
| `IMAGE_EDIT_ENABLED`·`IMAGE_EDIT_OPERATOR_CONFIRMED` | 둘 다 | true | AI 수정본 |
| `MOCK_EXAM_ANALYSIS_ENABLED` | 둘 다 | true | 합격작 비교 |
| `MOCK_EXAM_SHOW_DEMO` | Render | false 권장 | 다른 대학 시연용 경향 숨김 (운영 DB에는 시연 경향 없음) |
| `AI_TEENS_ENABLED`·`AI_TEEN_GUARDIAN_REQUIRED` | 둘 다 | true | 청소년 허용 의사 표시 (단독으로는 열리지 않음) |
| `AI_TEEN_GUARDIAN_IDENTITY_VERIFIED` | 둘 다 | **false 유지** | 보호자 동의 확인 방식이 법률 검토로 확정됐을 때만 true (§8) |
| `AI_UNDER14_ENABLED`·`AI_ZDR_APPROVED` | 둘 다 | false | 만 14세 미만 외부 AI 금지 |
| `WORKER_PARALLEL_JOBS` | var | 3(기본) | Worker 동시 처리 |
| `MOCK_EXAM_INLINE_ON_API` | Render | false | 켜지 않는다 |
| `AI_*_CONSENT_VERSION` | 둘 다 | 비움(코드 기본) | 동의서 버전. 바꾸면 양쪽 동시에 |

## 5. AI 공급자·모델·비용 한도

| 기능 | 모델 | 한도 |
| --- | --- | --- |
| 첨삭 정리·STT 보정 | `gpt-6-luna` (Responses API, `store:false`) | 학생 하루 `AI_SUMMARY_DAILY_LIMIT`(5) |
| 성장 설명·맞춤 과제 | `gpt-6-luna` | 리포트·데이터 단위 중복 방지, 브리핑 자동 새로고침 6시간 |
| AI 수정본 | `gpt-image-2.5-flare` medium | 학생 하루 3·한 달 20, 서비스 하루·월 예산(`IMAGE_EDIT_SERVICE_*`) |
| 실기 모의고사 비교 | 특징 `gpt-6.1-terra`, 글 `gpt-6-luna` | 학생 하루 3·한 달 30, 서비스 월 US$3(`MOCK_EXAM_BUDGET_USD`) |
| 안전 검사 | `omni-moderation-latest` (무료) | — |

실측 단가(2026-12): 모의고사 비교 1회 약 US$0.015, AI 수정본 1회 약 US$0.02~0.12, 첨삭 정리·성장 글 1회 약 US$0.001.
AI 수정본 비용은 **결과를 주지 못해도**(안전 검사 차단) 응답 토큰으로 기록하고 `cost_basis`로 근거를 구분한다
(`TOKENS` 응답 토큰 × 공식 단가 / `ESTIMATED` 응답을 받지 못해 1회 예상 비용 / `NONE` 비용 없음). 결과 제공 여부는
`status`(SUCCEEDED·STORING만 제공, FAILED+`AI_CONTENT_FLAGGED`는 차단, CANCELLED는 취소·철회·삭제)로 따로 본다.
서버 비용: Render 무료 플랜·GitHub Actions(공개 저장소)·OpenAI 사용량 과금. Vercel·Supabase 요금제는 각 대시보드에서 확인(코드는 유료 전용 기능에 의존하지 않음).

## 6. 연령별 이용 정책 (v1.6.3)

| 연령 (AI 동의 때 입력한 생년월, 계정에 고정) | 외부 AI | 그 밖의 기능 |
| --- | --- | --- |
| 만 14세 미만 | 차단 (가입도 받지 않음: 가입 화면 '만 14세 이상' 확인) | — |
| 만 14~18세 (민법상 미성년자) | **차단 유지** — 안내문 + 필수 체크 2개를 기록하지만, 보호자 동의 확인 방식이 확정될 때까지 이용 불가 | 모두 이용 |
| 만 19세 이상 | 기능별 동의 후 이용 | 모두 이용 |

AI 없이 쓰는 기능(작품·사진·아카이브·글/음성 피드백·서버 STT·모의고사 응시·제출)은 연령과 무관하게 이용한다.
생년월은 처음 AI 동의 때만 저장하고(연·월), 다른 값으로 다시 동의하면 409 `AI_AGE_LOCKED`. 잘못 입력한 경우의 정정은
운영자가 DB에서 직접 처리해야 한다(`profiles.ai_birth_year_month`).

## 7. 보호자 동의 방식과 한계

- 학생 체크(필수 2개, 기본 해제): "부모 또는 법정대리인에게 AI 기능 이용에 대한 동의를 받았습니다", "AI 기능 이용 및 개인정보
  처리 안내를 확인했습니다" → `ai_processing_consents.minor_attested_at`. **학생 본인의 확인 기록**이며 보호자 동의·본인인증 완료로
  표시하지 않는다.
- 보호자 직접 확인 링크(7일·1회용·해시 저장, 학생 본인 로그인 상태로는 확인 불가)는 코드에 남아 있으나, 청소년 외부 AI가 꺼져
  있는 동안은 링크를 발급하지 않는다(보호자 개인정보를 미리 받지 않음).
- 근거: OpenAI Services Agreement §3.3(c)는 "보호자 동의 없이" 미성년자 이용을 금지하나 확인 방법을 정하지 않는다. Under-18 guidance는
  나이에 맞는 콘텐츠 필터·고지·모니터링/신고/위험 대응 경로를 요구한다. 학생 자기 확인만으로 보호자 동의를 받았다고 보기 어렵고,
  유료 본인인증을 쓰지 않기로 했으므로 **만 14~18세 외부 AI는 비활성**으로 둔다. 다시 열려면: 법률 검토로 보호자 동의 확인 방식을
  확정 → `AI_TEEN_GUARDIAN_IDENTITY_VERIFIED=true` (양쪽).
- 동의 기록: 동의 일시·연령 구간·동의서 버전·상태(유효/보호자 대기/연령 제한)·철회 시각을 보관(철회해도 이력 유지). 마이페이지
  > 설정에서 기능별로 확인·철회.

## 8. AI 안전장치와 위험 대응

- 모든 AI 글 결과·입력 이미지(모의고사·AI 수정본 전후)를 OpenAI Moderation으로 검사. 걸리면 결과를 주지 않는다
  (`AI_CONTENT_FLAGGED`), 검사 실패 시에도 주지 않는다(`MODERATION_UNAVAILABLE`, 재시도). 폭력 묘사 이미지는 미술 주제라 통과.
- 입력 글·지시문에서 자해 위험 → 처리 중단(`AI_SELF_HARM_RISK`) + 학생 화면에 자살예방상담전화 109·청소년상담 1388 안내.
- AI 결과 아래 고지 "AI가 만든 결과예요… 이상하거나 불편한 내용은 선생님이나 학원에 알려 주세요".
- `safety_identifier`(사용자 ID 해시)를 모든 OpenAI 요청에 보낸다. 요청·응답 원문은 로그에 남기지 않는다.
- **v1.6.3: AI 전용 신고 버튼·운영자 신고 화면·운영자 알림은 운영 범위에서 제외**(API 404). 차단 기록은 작업 행
  (`ai_processing_jobs.last_error_code`)과 Worker 로그 `ai output blocked by safety check`에 남는다. 이전 `ai_safety_reports`
  표·기록은 보관만 한다(RLS, 앱 접근 불가). 운영자가 상시 확인하는 체계는 없다 → 남은 제한 §14.
- 운영자(ADMIN) 권한 체계는 학원 심사 API에 쓰이므로 유지하되, 운영자 계정은 만들지 않았다.

## 9. 장애 대응

| 증상 | 확인 | 조치 |
| --- | --- | --- |
| 사이트 열림·API 실패 | `curl https://art-mate-dwc9.onrender.com/api/v1/health/db` | `schema_status`가 `behind`면 DB 마이그레이션 먼저 (§11). Render 무료는 쉬다가 첫 요청에 30~60초 걸림 |
| AI 작업이 오래 대기 | `GET /api/v1/meta/worker-status`, GitHub Actions `stt-worker` 실행 기록 | `gh workflow run stt-worker.yml --ref main` 수동 실행. 실패 로그의 오류 코드 확인 |
| OpenAI 오류 `LLM_QUOTA_EXCEEDED` | OpenAI 결제·한도 | 충전 전까지 AI만 멈춤 (나머지 기능 정상) |
| 비용 상한 도달 | `MOCK_EXAM_BUDGET_REACHED`, `SERVICE_BUDGET_EXCEEDED` | 다음 달 자동 해제, 필요 시 한도 변수 조정 |
| 특정 AI 기능 끄기 | — | 해당 `*_ENABLED=false` (Render·vars 둘 다) |

## 10. Worker 실행·오류 복구

- `stt-worker.yml`: 15분 예약 + API의 즉시 실행 요청, 동시에 하나만(concurrency). 큐 선점은 DB `SKIP LOCKED`라 중복 처리 없음.
- 실패: 재시도 가능한 오류는 지수 대기로 최대 3회, 처리 여부가 불분명한 이미지 호출(`IMAGE_RESULT_UNKNOWN`)은 재호출하지 않고 예상
  비용으로 기록. Worker가 중간에 멈추면 lease 만료 뒤 다음 실행이 이어받는다.
- 작품 삭제와 결과 저장이 겹치면 Worker가 작품 행을 먼저 잠가 교착 없이 삭제가 끝나고, 삭제된 작품에는 결과를 저장하지 않는다.

## 11. 백업·마이그레이션·배포·롤백

- 백업(읽기 전용): PostgreSQL 17 `pg_dump -Fc -n public -n artmate_private -n auth -n storage -f prod.dump "$URL"` →
  `pg_restore -l`로 검증, SHA256 보관. 저장소 밖(`C:\Users\user\artmate-backups\`)에 둔다.
- 마이그레이션: **먼저 운영 DB**, 그다음 코드. `cd backend && ENV_FILE=.env.production ALLOW_PRODUCTION_MIGRATIONS=true uv run alembic upgrade head`
  → `uv run python -m scripts.check_db_revision`. 마이그레이션은 추가 전용으로 작성(이전 코드 호환). 현재 head **0023**.
- 배포: PR → CI(lint-test·docker-build·db-revision·Vercel) → main 병합 → Render·Vercel 자동 배포, Worker는 실행 때 main을 받음.
- 롤백: Render·Vercel 대시보드에서 이전 배포로 되돌리기(코드만). DB는 추가 전용이라 이전 코드와 호환되므로 보통 되돌리지 않는다.
  꼭 필요하면 `alembic downgrade <rev>`(개발 DB에서 먼저 확인) 또는 백업 덤프로 `pg_restore`(운영 데이터 손실 범위 확인 후).

## 12. 대학·합격작 데이터

- 대학·학과·실기고사: JSON 카탈로그 → `uv run python -m scripts.mock_exam_catalog data/mock_exam/<file>.json [--dry-run]`
  (멱등 upsert, 삭제 없음, 숨김은 `is_active=false`). 형식·작성법: [mock-exam-data-guide.md](mock-exam-data-guide.md).
  실제 데이터가 없는 대학에 경향·문제를 만들지 않는다. 공식 모집요강으로 확인한 값만 `VERIFIED`.
- **대학 로고**: 원본은 `campus-logo/`(Git 제외), 112px 정사각 사본은 `frontend/public/university-logos/`(커밋됨). 사본 생성:
  `cd backend && uv run python -m scripts.prepare_university_logos ../campus-logo ../frontend/public/university-logos`.
  매핑은 `frontend/src/features/mockExams/universityLogos.js` 한 곳(slug→파일·`rightsConfirmed`). 2026-12-03 운영자 확인으로
  **9개 대학 모두 사용 허락 → 운영 표시**(허락 문서는 운영자 보관). 새 대학은 허락을 받은 뒤에만 `rightsConfirmed: true`.
  허락이 철회되면 해당 대학을 false로 바꾸고 사본을 지운다. 로고는 대학 식별용이며 제휴·인증으로 표현하지 않는다
  (대학 선택 화면 하단 비제휴 고지).
- **실기 문제·주제물 이미지 (건국대 2024·2025 수시 공통 실기)**: 문제 문구·주제물은 `data/mock_exam/real/konkuk.json`.
  주제물 6장은 사용자 제공 재현 이미지 `건국대 2024 실기문제.png`·`건국대 2025 실기문제.jfif`(저장소 루트, Git 제외,
  백업 `artmate-backups/prod-before-exam-problems-20261203/`)에서 `scripts/crop_exam_materials.py`로 직접 크롭한 사본
  (`frontend/public/mock-exam-materials/konkuk/<학년도>/`, Vercel 제공, DB에는 `/mock-exam-materials/...` 경로).
  **재현 자료**(원 출처 미기재, 대학 공식 출제 원본 아님, 공개 배포 권한 미확인)라 `data_status`는 UNVERIFIED 그대로,
  학과 연결(`mapping_status`)도 바꾸지 않았다. 권한 문제가 생기면 JSON의 `materials`를 비우고 다시 가져온 뒤 사본을 지운다.
- 합격작 추가·분석: 이용 권한 확인 → 비공개 저장소(`backend/data/mock_exam/private/`, Git 제외)에 이미지·manifest →
  `scripts.mock_exam_analyze register/metrics/run-all --model gpt-6.1-terra --trend-model gpt-6-luna` (작품별 결과는
  분석 버전+모델로 캐시되어 **다시 호출하지 않음**, 후보 탐색·OpenCV 지표도 재사용). 운영 반영은 `scripts.mock_exam_transfer --model gpt-6.1-terra [--dry-run]`
  (선별 이전, 멱등). 설계·결과: [mock-exam-analysis-v1.5.md](mock-exam-analysis-v1.5.md).
- 현재 운영 데이터: 건국대(글로컬캠퍼스 합격 재현작) 2024 수시 11점·2025 수시 12점, OpenAI 분석(`gpt-6.1-terra`, 분석 버전
  `v1.5.0.p3.t1`)·학년도 공통 특징·두 학년도 경향, 고사 시간 4시간(입학처 공지), 문제 원문 미공개. Gemini 연구 결과는 개발 DB·백업에만
  있고 운영과 섞지 않는다. 학생에게는 글만 보이고 지표·점수·모델명은 보이지 않는다.

- **서비스 로고(v1.7)**: 원본은 저장소 루트 `ART MATE 로고.svg`(Git 제외, 1420px PNG 내장). 앱 안 로고·favicon·홈 화면/PWA
  아이콘은 `cd backend && uv run python -m scripts.prepare_brand_icons "../ART MATE 로고.svg" ../frontend`로 만든다.
  바꾸면 `index.html`·`manifest.webmanifest`의 `?v=`를 함께 올린다(서비스 워커 없음). 이미 홈 화면에 추가한 앱은 지우고 다시 추가해야 바뀐다.
- **합격작 비교 단계별 요약(v1.7)**: 같은 비교 응답 1회에서 단계별 키워드·항목을 함께 받아 검증(근거 특징 키만, 숫자·평가어 금지)한 뒤
  `mock_exam_internal_analyses.comparison.feedback_sections`에 저장(마이그레이션 없음). 이전 결과는 요약이 없어 키워드만 분석된 특징
  이름으로 붙이고 기존 글을 그대로 보여 준다(추가 AI 호출 없음).

## 13. 운영 테스트 정리

운영 점검은 테스트 계정으로만, 테스트 작품 제목은 `[E2E]`로 시작하게 한다. 끝나면 앱 삭제 API로 지우고, 켰던 AI 동의는 철회한다
(`e2e/prod_smoke.py --write`는 자동 삭제). 실제 학생 데이터·테스트 계정의 기존 작품은 지우지 않는다.

## 14. 남은 법적·운영 제한

- 만 14~18세 외부 AI 비활성 (보호자 동의 확인 방식 미확정). 만 19세 미만이 대부분인 서비스 특성상 AI 기능 이용자가 제한된다.
- 만 14세 미만 가입 차단은 화면 확인(자기 신고)에 의존한다.
- AI 결과를 상시 확인하는 운영자·신고 창구가 없다 (자동 차단·안내·학원 경유 문의로 대체). OpenAI Under-18 guidance의 모니터링·신고
  요건을 이유로 청소년 AI를 열지 않는 근거 중 하나다.
- 건국대 데이터는 글로컬캠퍼스 재현작 기준(공식 평가 기준 아님), 다른 8개 대학은 준비 중.

## 15. 관련 문서

[ai-provider-minors-v1.6.md](ai-provider-minors-v1.6.md)(약관 근거) · [mock-exam-analysis-v1.5.md](mock-exam-analysis-v1.5.md) ·
[release-v1.6.2.md](release-v1.6.2.md)(속도 측정) · [deploy-db-revision-check.md](deploy-db-revision-check.md) ·
[stt-worker-github-actions.md](stt-worker-github-actions.md) · [development-guide.md](development-guide.md) · [privacy-and-data-policy.md](privacy-and-data-policy.md)

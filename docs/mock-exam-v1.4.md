# 실기 모의고사 v1.4 — 1단계 (대학 선택 → 응시 → 완성작 제출)

> 브랜치 `feature/mock-exam-phase1` · 마이그레이션 `0018` · 이번 단계는 **AI 분석을 실행하지 않는다.**

## 1. 범위

| 이번 단계 (동작함) | 다음 단계 (구조만 준비) |
| --- | --- |
| 실기 탭 → 실기 모의고사 메뉴, 대학 목록·검색·로고(기본 아이콘)·경향 표시 영역 | Gemini 합격작 특징 추출·공통점 탐색 |
| 학과·실기 그룹 / 통합 실기 분기, 학년도 → 수시·정시 → 실기 문제 | OpenCV 정량 지표 추출 |
| 실기 문제 상세 (확인된 항목만), 제시 소재 이미지 확대 | 실기고사별 공통 특징 집계·대학 경향 분석 |
| 응시 시작·타이머(서버 기준 복원)·임시 저장(일시정지)·이어서 진행 | 학생 작품 비교·자연어 피드백 |
| 단계별(스케치·중간·완성) 다중 사진 업로드·교체·삭제·확대, 최종 완성작 지정 | 외부 AI 전송 동의·미성년자 보호 절차 |
| 제출(제한 시간 초과도 허용)·제출 완료 화면·기록 조회·작품 아카이브 연동 | |

## 2. 사용자 흐름

```text
실기 탭 '실기 모의고사' → /mock-exams (새로 시작 · 대학 검색 · 진행 중 · 완료 기록)
  → /mock-exams/universities?q=           대학 카드: 로고 · 대학명 · 경향 or '합격작 경향 분석 준비 중'
  → /mock-exams/universities/:id?unit&year&track
        1. 학과·실기 그룹 (통합 실기면 생략) 2. 학년도 3. 수시·정시 4. 실기 문제
        (선택지가 하나뿐인 단계는 자동 선택, 선택은 주소에 남음)
  → /mock-exams/exams/:examId              실기 문제 상세 (합격작·공통점 비노출) → [실기고사 시작]
  → /mock-exams/attempts/:attemptId        타이머 · 문제 다시 보기 · 단계 사진 · 최종 완성작 · 제출/임시 저장/취소
  → /mock-exams/attempts/:attemptId/result 제출 완료 · 완성작 · 소요 시간 · 단계 · 비교 분석 '준비 중'
```

응시 1회 = 작품(`artworks`, `work_category=MOCK_EXAM`, 단계 `스케치·중간·완성`) 1개. 사진 업로드·교체·삭제,
HEIC 변환, 대표 사진·비율 처리, 타이머, 아카이브, 강사 텍스트·음성 첨삭은 **기존 작품 기능을 그대로** 쓴다.
제출하면 타이머를 멈추고 작품을 완료 처리한다(사진 변경 잠김, 첨삭은 계속 가능).

## 3. API (`/api/v1`, 학생 전용 · 관리자 전용 분리)

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/mock-exams/universities?q=` | 대학 카드 목록·검색 (공백 무시) |
| GET | `/mock-exams/universities/{id}` | 대학 + 실기 단위(학과 목록·경향·문제 수) |
| GET | `/mock-exams/units/{id}/practical-exams` | 실기 문제 카드 (학년도 최신순) |
| GET | `/mock-exams/practical-exams/{id}` | 실기 문제 상세 |
| POST | `/mock-exams/attempts` | 응시 시작 (201). 같은 실기고사 진행 중이면 그 응시 (200) |
| GET | `/mock-exams/attempts?status=` | 내 응시 기록 |
| GET | `/mock-exams/attempts/{id}` | 응시 상세 (실기 문제 + 타이머 + 비교 분석 상태) |
| POST | `/mock-exams/attempts/{id}/submit` | 완성작 제출 (`final_photo_id` = 완성 단계 사진). 멱등 |
| DELETE | `/mock-exams/attempts/{id}` | 진행 중 응시 취소 (작품 삭제) |
| GET | `/admin/mock-exams/practical-exams/{id}/internal` | **ADMIN** 내부 분석 현황 (합격작 수·공통 특징·빈도·분포) |

경로·스키마 이름은 `practical-exams`·`PracticalExam*`·`MockExamUnit*`을 쓴다. v0.5.1에서 제거한 옛 '시험' 기능
(`/exams`, `Exam*`)이 다시 노출되지 않는지 검사하는 기존 테스트(`test_v051_api_surface`)를 약화하지 않기 위해서다.

임시 저장·이어서 진행은 기존 `POST /artworks/{id}/timer/events` (PAUSE/RESUME). 오류 코드:
`MOCK_EXAM_NOT_IN_PROGRESS`, `MOCK_EXAM_FINAL_PHOTO_INVALID` (409).

## 4. 내부 분석 데이터와 학생 공개 데이터 분리

1. **표 분리**: 학생에게 보일 글은 `trend_summaries`·`mock_exam_feedbacks`(글만, `PUBLISHED`만)에, 수치·근거는
   `accepted_work_metrics`·`accepted_work_features`·`exam_common_features`·`trend_analyses`·
   `mock_exam_internal_analyses`에 둔다.
2. **스키마 분리**: 학생용 Pydantic 응답(`app/schemas/mock_exams.py`)에는 지표·점수·유사도·표본 수·모델 필드가 없다.
   내부 값은 `Admin*` 스키마에만 있다. 합격작은 `has_accepted_works`(bool)만 노출.
3. **코드 분리**: 학생용 서비스 메서드는 내부 분석 표를 읽지 않는다 (합격작 존재 여부만 조회).
4. **권한**: 학생 API는 `STUDENT`만, 내부 API는 `ADMIN`만. 응시·작품·사진은 소유자만 (다른 학생은 404).
5. **DB**: 새 표 16개 모두 RLS 활성화(정책 없음) → Supabase PostgREST로 직접 조회 불가, 백엔드만 접근.
6. **기능 플래그**: `MOCK_EXAM_ANALYSIS_ENABLED`(기본 false). 1단계는 설정과 무관하게 `comparison.enabled=false`,
   공개 피드백 행이 있어도 학생에게 보내지 않는다. 제출해도 분석·AI 작업을 만들지 않는다(테스트로 확인).
7. 테스트 `assert_student_safe`가 학생 응답 전체에서 내부 키(similarity·score·metrics·frequency·sample_size·
   embedding·confidence·model 등)를 찾으면 실패한다.
8. 테스트 `test_student_api_schemas_have_no_internal_fields`: OpenAPI에서 `/mock-exams/*`의 모든 성공 응답 스키마를
   재귀적으로 펼쳐 내부 필드가 없는지, 내부 필드는 `/admin/mock-exams/*`에만 있는지 확인한다 (응답 값이 아니라
   **스키마 자체**를 검사하므로 데이터가 비어 있어도 걸러진다).
9. 테스트 `test_new_tables_rls_enabled_without_policies`: 16개 표 모두 RLS 켜짐 + 정책 0개.

**OpenCV 지표·통계의 경로 (2단계에서 그대로 지킬 것)**: `accepted_work_metrics.metrics` / `exam_common_features.
metric_distribution` / `trend_analyses.stats` / `mock_exam_internal_analyses.metrics·comparison` → 내부 계산과
Gemini 프롬프트의 근거로만 사용 → 학생에게는 `mock_exam_feedbacks`의 글 4칸(공통 특징·공통점·차이점·개선 방향)과
`trend_summaries`의 태그·요약문만. 글에 숫자를 옮겨 쓰지 않도록 생성·검수 단계에서 막는다(2단계 과제).

## 5. DB 변경 (`0018`, 새 표만 추가 · 기존 표 변경 없음)

| 구분 | 표 | 핵심 |
| --- | --- | --- |
| 카탈로그 | `universities` | slug·이름·캠퍼스·로고 URL/출처·`data_status`·출처 메모·정렬 |
| | `departments`, `exam_units`, `exam_unit_departments` | 학과 ↔ 실기 단위(학과별/그룹/학부/통합), **적용 학년도 범위** |
| | `practical_exams` | 실기고사 고유 ID = 단위 × 학년도 × 수시·정시 × 문제. 원문·주제·제시 소재·조건·시간·재료·용지·문제 이미지·검증 상태 |
| | `practical_exam_materials` | 제시 소재 이미지 |
| 내부 분석 | `art_feature_taxonomy` | 표준 특징 키·범주(15)·동의어·병합 이력 |
| | `accepted_works` | 실기고사 1개에 연결, 원본/분석용 경로 분리, sha256 중복 방지, 출처·이용 권한·품질 |
| | `accepted_work_metrics` | OpenCV 지표 + 지표별 신뢰도 (버전별) |
| | `accepted_work_features` | Gemini 특징 1개 = 1행: 표준 키·원문 표현·근거·신뢰도·모델·버전·일자 |
| | `exam_common_features` | 실기고사별 특징 빈도(관찰 작품 ID 배열)·표본 수·지표 분포 — 자체 알고리즘 계산값 |
| | `trend_analyses` | 대학·단위·학과별 연도 경향 통계 (수시·정시 통합) |
| | `mock_exam_internal_analyses` | 학생 완성작 내부 분석 (1단계: 생성 안 함) |
| 학생 공개 | `trend_summaries` | 태그 + 300자 이내 요약, DRAFT/PUBLISHED/HIDDEN |
| | `mock_exam_feedbacks` | 공통 특징·공통점·차이점·개선 방향 (글만) |
| 응시 | `mock_exam_attempts` | 학생 × 실기고사 × 작품(1:1), 시작/제출/종료 시각, 최종 완성작 FK, 작업 시간, 제한 시간 초과. 진행 중 응시는 학생 × 실기고사당 1개 (부분 유니크) |

`pgvector`·이미지 임베딩은 쓰지 않는다. 기존 `target_universities`(학생이 직접 입력하는 지망 대학)와는 용도가 달라 중복이 아니다.

### 5.1 표 관계

```text
universities ─┬─< departments ─┐
              ├─< exam_units ──┴─< exam_unit_departments (단위↔학과 N:M + 적용 학년도)
              │        └─< practical_exams ─┬─< practical_exam_materials
              │                             ├─< accepted_works ─┬─< accepted_work_metrics
              │                             │                   └─< accepted_work_features ··> art_feature_taxonomy.key
              │                             ├─< exam_common_features ··> art_feature_taxonomy.key
              │                             └─< mock_exam_attempts >── artworks (1:1, 소유자 일치 복합 FK)
              │                                       ├─< mock_exam_internal_analyses >── artwork_photos
              │                                       └─< mock_exam_feedbacks (analysis_id → internal, SET NULL)
              ├─< trend_analyses (대학/단위/학과 범위)
              └─< trend_summaries (analysis_id → trend_analyses, SET NULL)
(──< FK, ··> 문자열 키 참조: 분류 키 병합·버전 관리 때문에 FK로 묶지 않음)
```

### 5.2 역할·필요성·RLS (16개 모두 RLS ON, 정책 없음 → anon/authenticated 직접 접근 불가, 백엔드만)

| 표 | 역할 | 1단계 사용 | 필요한 이유 / 접근 |
| --- | --- | --- | --- |
| `universities` | 대학 카탈로그 | 사용 | 목록·검색·로고·데이터 상태. 학생 읽기(API) |
| `departments` | 모집 학과 | 사용 | 학과명은 학년도·그룹이 바뀌어도 같은 행으로 유지 |
| `exam_units` | 같은 실기를 보는 단위 (학과별·그룹·학부·통합) | 사용 | 비교의 기준 단위. 학과 ≠ 실기 단위라 분리 |
| `exam_unit_departments` | 단위↔학과 N:M + 적용 학년도 | 사용 | 해마다 그룹 구성이 바뀌는 대학 대응 |
| `practical_exams` | 실기고사 고유 ID (단위×학년도×전형×문제) | 사용 | 응시·합격작·비교의 기준 키 |
| `practical_exam_materials` | 제시 소재 이미지 0~N장 | 사용(데이터 없음) | 이미지 수가 가변이라 별도 표 |
| `mock_exam_attempts` | 응시 1회 ↔ 작품 1개 | 사용 | 작품은 학생이 고칠 수 있으므로 응시 당시 실기고사·제한 시간·제출 시각·최종 완성작을 **고정 기록** |
| `art_feature_taxonomy` | 표준 특징 키·동의어 | 구조만 | Gemini 표현을 같은 키로 묶어야 빈도 계산 가능. ADMIN·Worker만 |
| `accepted_works` | 합격작 이미지 (실기고사 1개에 고정) | 구조만 | 원본/분석본 분리, 출처·이용 권한, 중복 방지. ADMIN·Worker만 |
| `accepted_work_metrics` | OpenCV 지표 + 신뢰도 (버전별) | 구조만 | 내부 전용 |
| `accepted_work_features` | 작품별 Gemini 특징 1개 = 1행 | 구조만 | 빈도를 LLM이 아닌 개별 행 집계로 계산하기 위함. 내부 전용 |
| `exam_common_features` | 실기고사별 공통 특징 + 빈도·분포 | 구조만(관리자 API 조회) | 자체 통계 결과. 내부 전용 |
| `trend_analyses` | 대학·단위·학과별 연도 경향 통계 | 구조만 | 수시·정시 통합 집계. 내부 전용 |
| `trend_summaries` | 학생에게 보일 경향 태그·요약 | 사용(공개분만, 현재 0건) | 통계(`trend_analyses`)와 공개 글을 분리. `PUBLISHED`만 학생 노출 |
| `mock_exam_internal_analyses` | 학생 완성작 내부 분석 | 구조만(1단계 0건 보장) | 내부 전용 |
| `mock_exam_feedbacks` | 학생에게 보일 비교 피드백 글 4칸 | 구조만(1단계 비노출) | 내부 분석과 공개 글 분리, 검수 후 `PUBLISHED`만 |

### 5.3 중복 구조 검토

- **의도된 분리 (중복 아님)**: `trend_analyses`(수치) ↔ `trend_summaries`(글), `mock_exam_internal_analyses`(수치) ↔
  `mock_exam_feedbacks`(글). 같은 표에 두면 학생 API가 실수로 수치 열을 읽을 위험이 생기므로 표 단위로 나눴다.
- **의도된 스냅숏**: `mock_exam_attempts.time_limit_minutes`·`elapsed_seconds`는 `artworks.time_limit_minutes`·타이머와
  값이 겹친다. 작품 정보는 학생이 수정할 수 있어서(테스트: 제출 후 작품 제한 시간을 60분으로 바꿔도 응시 기록은 240분),
  응시 당시 값을 따로 고정한다.
- **의도된 비정규화**: `accepted_work_features.category`·`exam_common_features.category`는 분류표에서 찾을 수 있지만,
  분류 키가 병합·변경돼도 분석 당시 범주를 보존하려고 함께 저장한다(분석 버전과 같은 이유).
- **불필요한 중복은 찾지 못함.** 다만 2단계 구현 전 재검토할 점: 1단계에서는 7개 내부 분석 표가 비어 있다(구조만 준비).
  실데이터·검증(§9) 후 쓰지 않는 열·표가 확인되면 2단계 마이그레이션에서 정리한다.

## 6. 대학·학과 데이터

> 실제 데이터 작성·등록 절차, JSON 템플릿, 합격작·학생 작품 이미지 등록 방법: **[mock-exam-data-guide.md](mock-exam-data-guide.md)**
> (템플릿 `backend/data/mock_exam/templates/`, 검사 `scripts/mock_exam_validate.py`, 합격작 파일은 `data/mock_exam/private/` — 커밋 안 됨)

- 데이터는 `backend/data/mock_exam/*.json` → `uv run python -m scripts.mock_exam_catalog <file> [--dry-run]`
  (멱등 upsert, 삭제 없음). 실제 건국대 학과·그룹·기출 문제·제시 소재가 오면 JSON만 추가하면 되고 **프론트 수정은 필요 없다**.
- 대학 후보 10곳(요청에 따라 축소): 건국대학교, 이화여자대학교, 국민대학교, 서울대학교, 서울과학기술대학교, 성균관대학교,
  중앙대학교, 경희대학교, 한양대학교 ERICA, 숙명여자대학교. **모두 `UNVERIFIED`** — 미대 실기 시행 여부·캠퍼스·모집단위는
  공식 모집요강 확인 전이라 실기 단위·문제를 넣지 않았다(화면: '실기고사 데이터 준비 중', '공식 확인 전').
- 로고: **10곳 모두 기본 대학 아이콘 유지** (2026-12-01 공식 홈페이지 UI 안내 확인 결과, 상업 서비스에서의 사용을 허용한다고
  확인된 대학 없음). 승인을 받으면 `logo_url`·`logo_source`(승인 근거)만 채우면 된다.

  | 대학 | 확인 내용 |
  | --- | --- |
  | 서울대학교 | 정장(교표)은 상표 등록, **허가 없는 상업적 사용은 상표권 저촉**. 외부 사용은 산학협력단 지식재산관리부 허가 |
  | 이화여자대학교 | UI는 **허가 없이 변경하거나 상업적 목적으로 사용할 수 없음**. 파일은 교직원 포털에서만 제공 |
  | 국민대학교 | UI 2.0 사이트(ui.kookmin.ac.kr)에서 자료 제공. 가이드는 임의 변경 금지·담당 부서 문의, 외부 사용 허용 조항 확인 못 함 |
  | 성균관대학교 | 시그니처·엠블럼 사용 규정(변형 금지)만 공개, 외부·상업 사용 조건은 공개 자료에 없음 (홍보팀 문의) |
  | 건국대학교 | 2025년 새 UI(워드마크·엠블럼) 발표, 외부 사용 조건이 담긴 매뉴얼은 찾지 못함 |
  | 중앙대·경희대·서울과기대·한양대 ERICA·숙명여대 | 외부·상업 사용 조건을 공개 자료에서 확인하지 못함 |

  → 공통적으로 UI는 대학 상표이고 외부 사용은 홍보 부서 승인 대상이다. 각 대학 홍보팀에 서면 승인을 받은 뒤 적용한다.
- 시연용 임시 데이터(`demo.json`, 모두 `DEMO`, 화면에 '시연용 임시 데이터' 표시):
  - 건국대학교: `[임시] 학과별 실기 예시`(학과 A, 2026 수시·2026 정시·2025 수시), `[임시] 공동 실기 그룹 예시`(학과 B·C, 2026 정시 문제 2개)
- 테스트 전용 (`test_only.json`): 가상 대학 `ART MATE 테스트대학교`(slug `test-artmate-unified`, `[임시] 통합 실기`, 학과 선택 생략 확인용).
  slug가 `test-`로 시작하는 대학은 **`APP_ENV`가 development/test일 때만** 학생에게 보이고, staging/production에서는 DB에 있어도
  목록·상세·문제·응시 시작 모두 404. 가져오기 스크립트도 staging/production에서는 이 파일을 거부한다(종료 코드 3).
- 실제 데이터로 교체하는 방법: 같은 키(대학 slug / 단위 name / 실기고사 학년도·전형·title)로 JSON을 만들어 가져오면 갱신,
  새 이름이면 추가된다. 임시 행은 `is_active=false`로 숨기거나 `MOCK_EXAM_SHOW_DEMO=false`로 DEMO 전체를 숨긴다.
  이미 응시한 기록은 실기고사가 숨겨져도 학생 기록에 남는다.
  - 문제 원문은 "실제 기출 문제가 아닙니다"라고 명시. 주제·제시 소재·조건은 비워 둠(임의 생성 안 함).
  - 실제 데이터가 들어오면 `MOCK_EXAM_SHOW_DEMO=false` 또는 해당 행 `is_active=false`.

## 7. 향후 분석 구조 (Gemini + OpenCV + 자체 통계)

```text
합격작 등록 → 전처리(종이 검출·원근·방향·해상도, 원본/분석본 분리, 품질·중복 판정)
  → OpenCV 지표 (신뢰도 함께)          → accepted_work_metrics
  → Gemini 개별 특징 (JSON 스키마 출력) → 표준 키 매핑 → accepted_work_features
  → Gemini 다중 이미지 공통 후보 → 개별 작품에서 실제로 나타나는지 재확인
  → 자체 알고리즘: 빈도·분포·이상치·표본 수 → exam_common_features (+ 근거·신뢰도·버전)
  → 연도·단위 집계 (수시·정시 통합, 출제 조건 차이·특정 실기고사 편향 보정) → trend_analyses → 요약문 검수 → trend_summaries
학생 제출 → 같은 실기고사 ID의 합격작만 → 지표·특징 비교 → Gemini 글 피드백 → 검수 → mock_exam_feedbacks
```

- LLM은 빈도·수치를 만들지 않는다. 숫자는 개별 행에서 센 값만 쓴다.
- 기존 Gemini 연동(`app/integrations/ai/gemini.py`: REST·구조화 JSON 출력, 기본 `gemini-3.1-flash-lite`)을 재사용한다.
  Flash-Lite·Flash·Pro 계열 중 실제 사용할 모델은 **실데이터로 비교한 뒤** 정한다(아직 비교·호출하지 않음).
  기본안: 합격작 분석(최초 1회)은 정확도 우선, 학생 분석은 정확도·비용 균형.
- 소규모(합격작 10점 내외)에서는 새 모델을 학습하지 않는다.
- 학생 작품을 외부 AI로 보내기 전에: 별도 동의(기존 `VISUAL_CRITIQUE`와 같은 방식), 14세 미만 법정대리인 동의,
  국외 이전 고지, 학생별 사용량 한도가 필요하다.

### 내부 정량 지표 후보 (보조 데이터, 점수 아님)

| 범주 | 1순위 (재현성 높음) | 조건부 | 보류 |
| --- | --- | --- | --- |
| 색채 | 주요 색 k-means 점유율, 평균·분포 채도, 색상 엔트로피, 난색/한색 비율 | 영역(3×3)별 색 분포 | — |
| 명암 | 명도 평균·표준편차, 히스토그램 분위수, 밝은/어두운 영역 비율 | 영역별 명암 | 절대 명암 대비(촬영 노출 민감) |
| 구성 | 시각적 무게중심(명도·채도 가중), 3×3 밀도, 좌우·상하 대칭 | 화면 점유율·여백 (**종이 영역 검출 성공 시만**) | — |
| 방향·형태 | Hough 직선 방향 분포·대각선 성분 | 윤곽 곡률 (곡선 많음 ≠ 곡선형 구도) | — |
| 묘사·질감 | 영역별 엣지 밀도·공간 엔트로피 | GLCM·LBP (해상도 정규화 후) | 엣지 밀도를 묘사력으로 해석하는 것 |

모든 지표는 `reliability`(해상도·흐림·화이트밸런스·종이 검출·과보정 의심)를 함께 저장하고, 신뢰할 수 없으면 값을 비운다.
정확도 개선에 기여하지 않거나 촬영 환경에 민감한 지표는 검증(§9) 후 제외한다. 필요한 라이브러리: OpenCV(headless), NumPy,
scikit-image, scikit-learn — GPU 불필요. 분석은 API가 아니라 Worker에서 돌린다(API 이미지 크기 유지).

## 8. 기존 ArtCLIP 검토 결과

| 항목 | 결과 |
| --- | --- |
| 이 저장소의 구현 | **없음.** 현재 브랜치·`main`·원격 브랜치 전체에서 ArtCLIP/CLIP 모델 코드, `torch`·`open_clip`·`transformers`(서버) 의존성, 임베딩 저장(pgvector), 유사도 계산 코드를 찾지 못했다. 문서에는 "ArtCLIP·모의고사는 담당 팀원 별도 작업, 통합 방식 별도 결정"(feedback-archive-v1.2)으로만 언급된다. 프론트의 `@huggingface/transformers`는 브라우저 음성 인식(Whisper)용이다. |
| 모델명·버전·크기·메모리·추론 시간·전처리·임베딩·유사도 방식·라이선스 | 코드가 없어 **측정·확인 불가**. 담당 팀원의 코드·모델 파일이 있어야 확인할 수 있다. |
| 참고 (일반 CLIP 기준, 측정값 아님) | ViT-B/32 기반이면 가중치 약 0.6GB(fp32), ViT-L/14면 약 1.7GB. CPU 추론에 `torch`가 필요해 Docker 이미지가 수백 MB~1GB 이상 커지고 상시 메모리 1GB 이상을 쓴다. 현재 API 서버 의존성은 FastAPI·SQLAlchemy·Pillow 수준으로 가볍다. OpenAI CLIP 가중치는 MIT이나, 미세조정한 "ArtCLIP"은 원 모델·학습 데이터의 라이선스를 따로 확인해야 한다. |
| 기초디자인 분석 적합성 | 임베딩 유사도는 "비슷해 보이는지"만 알려 주고 공통점을 말로 설명하지 못한다. 기초디자인은 같은 제시물로 그려 화면이 서로 비슷하므로 유사도 값의 변별력이 낮을 가능성이 크다(실측 필요). |
| 유지·제거 권장 | 기존 기능이 이 저장소에 없으므로 **삭제할 것이 없다.** 담당 팀원 쪽 기능이 운영에 필요하면 API 서버에 넣지 말고 별도 서비스/Worker로 두는 것을 권장. 신규 모의고사 비교에서는 §9 검증에서 이득이 확인될 때만 보조 신호로 고려. |
| 신규 기능 독립성 | 모의고사 코드는 ArtCLIP·임베딩을 import·호출·저장하지 않는다. 백엔드 테스트·E2E가 ArtCLIP 없이 통과한다. |

## 9. AI 분석 검증 계획 (합격작 제공 후)

비교: Gemini Flash 단독 / Pro 단독 / Flash + OpenCV / Pro + OpenCV (ArtCLIP은 코드 확보·필요 시만).
평가: 특징 검출 정확도, 공통 특징 추출 정확도, 학생-합격작 차이 분석 정확도, 미술 강사 평가 일치도, 반복 분석 일관성,
촬영 환경 변화 안정성(같은 작품 다른 조명·각도), 없는 특징 생성률, 피드백 구체성·실용성, API 비용, 응답 시간, 서버 자원.
정량 지표가 정확도를 실제로 높이는지 지표별 제거 실험(ablation)으로 확인한다. 검증 전에는 특정 모델이 더 정확하다고 단정하지 않는다.

## 10. 테스트

- 백엔드 `tests/test_mock_exam_validate.py` (5, DB 없음): 현재 데이터 파일 통과, 템플릿 자리표시자 거부·채우면 통과,
  카탈로그 오류 11종·합격작 목록 오류 5종 검출, 템플릿의 임시 단위 숨기기 이름이 `demo.json`과 일치.
- 백엔드 `tests/db/test_v14_mock_exams.py` (17, +실제 데이터로 임시 데이터 교체): 가져오기 멱등, 검색·정렬·분기, 단위·학과·같은 학년도 다중 문제,
  경향 공개분만·합격작 여부만, DEMO 숨김, **테스트 대학 운영 환경 숨김·가져오기 거부**, 학생 전용, 응시 전체 흐름(이어서·일시정지/재개·
  단계 사진·완성작 검증·제출 멱등·재응시), 제한 시간 초과 제출, 취소·아카이브 삭제 후 재시작, **제출 작품의 아카이브 조회·수정·
  강사 첨삭 기록/수정/삭제·사진 잠금/재열기/교체/삭제·작품 삭제**, 다른 학생 404, 내부 키 비노출·AI 작업 미생성·피드백 비노출,
  **16개 표 RLS**, **학생 API 스키마에 내부 필드 없음**.
- 프론트 `features/mockExams/view.test.js` (6): 경향 문구, 상태 배지, 학년도·전형 묶기, 자동 선택, 서버 기준 경과 시간, 완성작 결정.
- E2E `e2e/local_mock_exam_flow.py` (88 검사, 모바일 390px·데스크톱 1280px): 실제 브라우저로 위 흐름 전체 + 새로고침 복원 +
  기존 화면 회귀 + 다른 학생 차단 + 외부 AI 요청 없음. 실행법은 `e2e/README.md`.

## 11. 다음 단계

1. 건국대 실제 학과·실기 그룹·기출 문제·제시 소재 JSON 작성(템플릿) → 검사 → `VERIFIED`로 가져오기, DEMO 숨김
2. 합격작 비공개 버킷·업로드 스크립트 (목록 파일 `accepted_works.json` 형식 그대로 사용)
3. 대학 홍보팀 서면 승인 후 로고 등록 (§6 표) — 그 전까지 기본 아이콘
4. 전처리·OpenCV Worker
5. Gemini 특징 추출 프롬프트·스키마, 표준 특징 분류 초안, §9 검증
6. 학생 작품 외부 전송 동의 화면·한도 → `MOCK_EXAM_ANALYSIS_ENABLED`

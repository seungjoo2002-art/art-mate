# 실기 모의고사 실제 데이터 등록 가이드

> 대상: 대학별 학과 분류, 건국대학교 기출 문제, 합격작 이미지를 준비하는 사람.
> 지금은 **개발·테스트 DB에만** 넣는다. 운영 DB 적용은 별도 승인 뒤에 한다(§6).
> 설계 배경: [mock-exam-v1.4.md](mock-exam-v1.4.md)

## 0. 한눈에 보기

| 무엇 | 어디에 작성 | 템플릿 | 저장소에 올림 | 등록 방법 |
| --- | --- | --- | --- | --- |
| 대학·학과·실기 단위·기출 문제·제시 소재·경향 문구 | `backend/data/mock_exam/real/<대학slug>.json` | `data/mock_exam/templates/catalog.template.json` | O (공개 입시 정보) | 검사 → 가져오기 스크립트 (§2–3) |
| 합격작 이미지 + 목록 | `backend/data/mock_exam/private/` | `data/mock_exam/templates/accepted_works.template.json` | **X** (`.gitignore`, 이용 권한 제한) | 지금은 검사만, DB·저장소 등록은 2단계 (§4) |
| 학생 작품 이미지 | 앱 화면 | — | — | 학생이 응시 화면에서 업로드 (§5) |

```bash
cd backend
# 1) 형식 검사 (DB 접속 없음)
uv run python -m scripts.mock_exam_validate data/mock_exam/real/konkuk.json
# 2) 개발 DB에 시험 적용 (반영 안 함)
uv run python -m scripts.mock_exam_catalog data/mock_exam/real/konkuk.json --dry-run
# 3) 개발 DB에 반영 (여러 번 실행해도 중복 없음)
uv run python -m scripts.mock_exam_catalog data/mock_exam/real/konkuk.json
```

`DATABASE_URL`이 가리키는 DB에 들어간다. 실행 전에 **운영 DB가 아닌지** 꼭 확인한다(`.env`·환경 변수).
Windows에서 한글이 깨지면 PowerShell에서 `$env:PYTHONIOENCODING="utf-8"`를 먼저 실행한다.

## 1. 데이터 구조 이해

```text
대학 (slug로 구분)
 └ 실기 단위 (이름으로 구분) — 같은 실기고사를 보는 묶음
     kind: DEPARTMENT 학과별 실기 / GROUP 여러 학과 공동 실기 / COLLEGE 학부 단위 / UNIFIED 대학 전체 통합
     └ 모집 학과 목록 (적용 학년도 범위 선택)
     └ 실기고사 = (학년도, 수시·정시, 문제 title)  ← 응시·합격작·비교의 기준 고유 키
          └ 제시 소재 이미지 0~N장
```

### 실기 단위(kind) 고르는 법

| 대학의 실제 방식 | kind | 단위 수 | 학생 화면 |
| --- | --- | --- | --- |
| 학과마다 다른 실기 문제 | `DEPARTMENT` | 학과 수만큼 | 학과 선택 → 학년도 → … |
| 몇 개 학과가 같은 문제 | `GROUP` | 그룹 수만큼 (departments에 학과 여럿) | 그룹 선택 → … |
| 학부·단과대학 단위 모집 | `COLLEGE` | 학부 수만큼 | 학부 선택 → … |
| 대학 전체가 같은 문제 | `UNIFIED` | **딱 1개** | 학과 선택 단계 생략 |

- 한 대학 안에 DEPARTMENT·GROUP을 섞어도 된다. UNIFIED는 섞을 수 없다(검사 오류).
- 학년도마다 그룹 구성이 바뀌면 같은 단위에 학과를 `{"name": "…", "first_year": 2025, "last_year": null}`로 적는다.
  구성이 아예 달라지면 새 단위를 만들고 예전 단위의 실기고사만 남긴다.
- **경향 분석은 실기 단위 기준이고 수시·정시를 합친다.** 학과별 실기 대학은 학과별로, 공동·통합 실기는 그 그룹·통합 단위로
  경향이 나온다. 그래서 같은 실기를 보는 학과를 하나의 단위로 정확히 묶는 것이 가장 중요하다.

## 2. 카탈로그 JSON 작성 (`catalog.template.json` 복사)

1. `backend/data/mock_exam/real/` 폴더를 만들고 템플릿을 `real/konkuk.json`으로 복사한다.
2. `<…>` 자리표시자를 모두 실제 값으로 바꾼다. **모르는 값은 지우거나 `null`** (추측해서 채우지 않는다).
   자리표시자가 남아 있으면 검사·가져오기가 멈춘다.
3. `_comment`처럼 `_`로 시작하는 키는 메모라서 무시된다. 지워도 된다.

### 필드 요약

| 위치 | 필드 | 필수 | 설명 / 제한 |
| --- | --- | --- | --- |
| 대학 | `slug` | ✓ | 영문 소문자·숫자·하이픈. **바꾸지 않는다**(키). 기존: `konkuk` `ewha` `kookmin` `snu` `seoultech` `skku` `cau` `khu` `hanyang-erica` `sookmyung`. `test-`로 시작하면 테스트 전용 |
| | `name` | 새 대학만 | 100자 |
| | `campus` | | 50자. 캠퍼스가 다르면 다른 slug로 |
| | `data_status` | | `VERIFIED`(공식 확인) / `UNVERIFIED`(후보) / `DEMO`(시연). VERIFIED면 `source_note` 필수 |
| | `source_note` | VERIFIED면 ✓ | 확인한 모집요강·페이지·확인일 (500자) |
| | `logo_url`, `logo_source` | | **지금은 비워 둔다**(기본 아이콘). 대학 홍보팀 서면 승인 후 https 주소 + 승인 근거 |
| | `sort_order` | | 작을수록 위 (기본 100, 건국대 1) |
| | `is_active` | | `false`면 학생 목록에서 숨김 |
| 단위 | `name` | ✓ | 100자. 학생 화면에 그대로 보임. **키라서 바꾸면 새 단위가 생긴다** |
| | `kind` | 새 단위면 ✓ | §1 표 |
| | `departments` | | 학과명 문자열 또는 `{name, first_year, last_year}` |
| | `description` | | 500자 |
| | `trend` | | §2.2 |
| 실기고사 | `admission_year` | ✓ | 학년도 (예: 2026) |
| | `track` | ✓ | `EARLY` 수시 / `REGULAR` 정시 |
| | `title` | ✓ | 같은 학년도·전형에 문제가 여럿이면 구분 이름 (예: `기초디자인 (1교시)`). 200자. **키** |
| | `practical_type` | | `BASIC_DESIGN` 기초디자인 / `THINKING_SHIFT` 사고의 전환 / `IDEA_EXPRESSION` 발상과 표현 / `DRAWING` 소묘 / `WATERCOLOR` 수채화 / `OTHER` |
| | `prompt_text` | | 실기 문제 원문 (길이 제한 없음) |
| | `topic` · `materials_text` · `conditions` | | 출제 주제(200) · 제시 소재 설명(500) · 출제 조건(1000) |
| | `time_limit_minutes` | | 분 단위 (예: 4시간 = 240). 응시 타이머에 쓰인다 |
| | `allowed_materials` · `paper_size` | | 사용 재료(300) · 용지 규격(50, 예: `3절`) |
| | `problem_image_url` | | 문제지 이미지 https 주소 (§2.1) |
| | `materials` | | 제시 소재 이미지 목록 `{image_url, caption, source_note}`. **목록 순서가 키**라 순서를 바꾸면 갱신·삭제된다 |
| | `data_status` · `source_note` | | VERIFIED면 출처 필수 |

### 2.1 문제지·제시 소재 이미지

- 현재 구조는 **공개 https 주소**를 저장한다(학생 화면에서 바로 표시).
- 대학이 공식 공개한 이미지이고 게시가 허용될 때만 그 주소를 쓴다. 이용 조건은 `source_note`에 적는다.
- 직접 촬영·스캔한 문제지를 올려야 하면 공개 이미지 저장 위치(예: Supabase 공개 버킷)를 따로 정해야 한다.
  운영 설정 변경이라 이번 단계에서는 만들지 않았다 → 이미지 없이 원문(`prompt_text`)만 먼저 넣어도 화면은 정상 동작한다.

### 2.2 경향 문구 (`trend`)

```json
"trend": {"tags": ["대비가 강한 색 배치", "주제부를 크게"], "summary": "한두 문장 요약", "status": "DRAFT"}
```

- 대학 전체(대학 객체에) 또는 실기 단위(단위 객체에)에 붙인다. 수시·정시를 합친 경향이다.
- **숫자·비율·점수를 쓰지 않는다** (검사에서 숫자가 있으면 오류). 태그 30자, 요약 300자 이내.
- `DRAFT`는 학생에게 안 보이고 `PUBLISHED`만 보인다. 2단계에서는 분석 결과로 초안이 생기고, 사람이 검수한 뒤 공개한다.

### 2.3 임시(시연용) 데이터 교체

템플릿 첫 부분이 이미 건국대 임시 단위를 숨기도록 되어 있다.

```json
{"name": "[임시] 학과별 실기 예시", "is_active": false},
{"name": "[임시] 공동 실기 그룹 예시", "is_active": false}
```

- 이름이 `demo.json`과 정확히 같아야 숨겨진다(테스트로 확인함). DB에 그 단위가 없으면 그냥 건너뛴다.
- 임시 문제로 이미 응시한 기록은 학생 기록에 남는다. 새로 시작만 막힌다.
- 다른 방법: 운영에서는 `MOCK_EXAM_SHOW_DEMO=false`로 DEMO 데이터를 한 번에 숨긴다.
- 가상의 `ART MATE 테스트대학교`(`test_only.json`)는 개발·테스트 환경에서만 보이고 운영에서는 자동으로 숨는다. 손댈 필요 없다.
- 이미 넣은 값을 고치려면 같은 키(대학 slug / 단위 name / 학년도·전형·title)로 다시 가져온다. 행은 삭제되지 않는다(숨기려면 `is_active: false`).

### 2.4 확인

```bash
uv run python -m scripts.mock_exam_validate data/mock_exam/real/konkuk.json      # 오류 0개가 될 때까지
uv run python -m scripts.mock_exam_catalog data/mock_exam/real/konkuk.json --dry-run
```

검사 항목: 필수 키, 값 종류(전형·실기 유형·kind·상태), DB 글자 수, 학년도 범위, 제한 시간 범위, 중복(대학·단위·학과·실기고사 키),
UNIFIED 단독 여부, VERIFIED 출처, 로고 승인 근거, https 주소, 경향 문구의 숫자, 남은 자리표시자.
가져오기 스크립트도 같은 검사를 먼저 하고, 오류가 있으면 DB에 쓰지 않는다.

## 3. 개발·E2E DB에 넣고 화면 확인

```bash
cd backend
$env:ENV_FILE=""; $env:APP_ENV="test"; $env:DATABASE_URL="postgresql://postgres@127.0.0.1:55432/artmate_e2e"   # PowerShell 예
uv run python -m scripts.mock_exam_catalog data/mock_exam/real/konkuk.json
```

그다음 `e2e/README.md`의 v1.4 절차로 로컬 서버·화면을 띄워 대학 → 학과(그룹) → 학년도 → 수시·정시 → 문제 상세를 확인한다.
테스트 `test_real_data_template_replaces_demo`가 같은 교체 과정을 자동으로 검증한다.

## 4. 합격작 이미지 등록

### 4.1 이번 단계에서 하는 일 / 하지 않는 일

- 하는 일: 이미지와 목록 파일을 정리하고 **검사 스크립트로 확인**한다.
- 하지 않는 일: DB(`accepted_works`)·저장소 업로드. 비공개 저장 버킷과 업로드 스크립트는 운영 설정 변경이 필요해서
  **2단계 첫 작업**으로 만든다. 지금 정리한 목록 파일을 그대로 쓰도록 맞춘다.

### 4.2 폴더 구성 (저장소에 올리지 않음)

```text
backend/data/mock_exam/private/          ← .gitignore (커밋되지 않음)
  accepted_works.json                    ← accepted_works.template.json 복사
  images/konkuk/2026-REGULAR/001.jpg
  images/konkuk/2026-REGULAR/002.jpg
  images/konkuk/2025-EARLY/001.jpg
```

### 4.3 이미지 준비 기준

| 항목 | 기준 |
| --- | --- |
| 형식 | JPG·PNG·WEBP (HEIC는 JPG로 변환) |
| 해상도 | 긴 변 **1500px 이상 권장** (미만이면 경고) |
| 촬영 | 종이 전체가 들어오게, 정면에서, 그림자·반사 없이, 자연광 또는 흰 조명. 배경과 종이가 구분되게 |
| 보정 | 밝기·색 과보정, 필터, 크롭으로 화면 일부 자르기 금지 (색·명암 분석이 틀어짐) |
| 개인정보 | 수험번호·이름·학원 로고·사람 얼굴이 보이면 가리거나 제외 |
| 1장 = 1작품 | 여러 작품을 한 사진에 찍지 않는다. 같은 작품 중복 금지 (검사가 같은 파일을 잡아냄) |
| 연결 | 반드시 **실기고사 1개**에 연결 (다른 학년도·전형·문제와 섞지 않음) |

### 4.4 목록 파일 작성

```json
{
  "exam": {"university_slug": "konkuk", "unit_name": "커뮤니케이션디자인학과",
           "admission_year": 2026, "track": "REGULAR", "exam_title": "기초디자인 (1교시)"},
  "file": "images/konkuk/2026-REGULAR/001.jpg",
  "source": "○○미술학원 제공 (2026-12-15 수령)",
  "usage_rights": "학원·작성자 서면 동의 — 내부 분석용, 외부 공개 금지",
  "data_status": "VERIFIED",
  "note": null
}
```

- `exam`의 5개 값은 카탈로그 JSON과 **글자까지 같아야** 한다(띄어쓰기 포함).
- `source`(출처)와 `usage_rights`(이용 권한)는 필수. 권리 확인이 안 된 이미지는 넣지 않는다.
- 합격작 이미지는 학생 화면에 **절대 표시되지 않는다**. 학생에게는 "합격작 데이터 있음/준비 중"만 보인다.

```bash
uv run python -m scripts.mock_exam_validate \
    --accepted-works data/mock_exam/private/accepted_works.json \
    --catalog data/mock_exam/real/konkuk.json
```

### 4.5 2단계에서 이어지는 처리 (참고)

목록 파일 → 비공개 버킷에 원본 저장 → `accepted_works` 행(sha256 중복 방지) → 전처리본(종이 검출·원근 보정)을 따로 저장 →
OpenCV 지표(`accepted_work_metrics`) · Gemini 특징(`accepted_work_features`) → 자체 통계로 공통 특징(`exam_common_features`) →
단위별 연도 경향(`trend_analyses`, 수시·정시 통합) → 검수한 짧은 문구(`trend_summaries`).
정량 지표는 내부 계산에만 쓰고, 학생에게는 글(공통 특징·공통점·차이점·개선 방향)만 보낸다.

## 5. 학생 작품 이미지 등록

학생 작품은 별도 파일 작업 없이 **앱에서** 등록된다.

1. 실기 탭 → 실기 모의고사 → 대학·학과·학년도·수시·정시·문제 선택 → **실기고사 시작** (타이머 시작, 작품 1개 생성)
2. 응시 화면의 단계 카드에 사진을 올린다: `스케치`(선택) · `중간`(선택) · `완성`(필수). 한 단계에 여러 장 가능(최대 30장).
   - 형식: JPG·PNG·WEBP·HEIC·HEIF (HEIC는 앱이 JPG로 바꿔 올림), 1장 최대 10MB
   - 올리는 즉시 저장된다. 교체·삭제·확대 가능
3. 완성 사진이 여러 장이면 **"합격작 비교에 쓸 최종 완성작"** 1장을 고른다.
4. **완성작 제출하기** → 제출 완료. 제한 시간을 넘겨도 제출할 수 있다(초과 여부만 기록).
5. 작품은 아카이브(모의시험 분류)에 남고, 강사 첨삭·녹음 등 기존 작품 기능을 그대로 쓴다.
   제출 후에는 사진이 잠기며, 작품을 다시 열면 사진을 바꿀 수 있다(응시 기록의 제출 정보는 그대로).

촬영 안내(학생에게 권장): 합격작과 같은 기준(§4.3)으로 종이 전체를 정면에서 찍는다. 2단계 비교 정확도에 직접 영향을 준다.

2단계에서 학생 완성작을 외부 AI(Gemini)로 보내기 전에 별도 동의·만 14세 미만 법정대리인 동의·국외 이전 고지가 필요하다.
1단계에서는 제출해도 외부로 전송되지 않는다(테스트로 확인).

## 6. 운영 DB 적용 (지금은 하지 않음)

승인 후 진행할 순서만 적어 둔다.

1. 운영 DB 백업 → 마이그레이션 `0018` 적용 (새 표만 추가, 기존 표 변경 없음)
2. `universities.json` → 실제 데이터 `real/*.json` 순서로 `--dry-run` 후 가져오기. `demo.json`은 운영에 넣지 않거나 넣었다면
   `MOCK_EXAM_SHOW_DEMO=false`. `test_only.json`은 운영에서 스크립트가 거부한다.
3. 프론트·백엔드 배포 → 운영 화면 확인

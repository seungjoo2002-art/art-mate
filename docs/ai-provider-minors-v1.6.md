# v1.6 AI 공급자·미성년자 이용 정책 (2026-12-02)

ART MATE는 미대 입시를 준비하는 고등학생(대부분 만 15~18세)이 쓰는 서비스다. 외부 AI 공급자의 **공식 약관**에서
미성년자 대상 서비스 사용이 허용된다는 근거가 확인된 공급자만 운영에 쓴다. 보호자 동의나 나이 확인을 없애는 방식으로
약관을 우회하지 않는다.

## 1. 공식 약관 확인 결과 (2026-12-02 열람)

| 공급자 | 문서 (URL) | 조항 | 결론 |
| --- | --- | --- | --- |
| Google AI Studio·Gemini API | https://ai.google.dev/gemini-api/terms (→ aistudio.google.com/docs/terms, Effective March 23, 2026) | **Age Requirements**: "You must be 18 years of age or older to use the APIs." / API Client가 "directed towards or is likely to be accessed by individuals under the age of 18"이면 사용 금지 | **운영 사용 불가** |
| Google Cloud Vertex AI | https://cloud.google.com/terms/service-terms §20 Generative AI Services, **(d) Age Restrictions** | "Customer will not, and will not allow End Users to, use a Generative AI Service as part of a website, Customer Application, or other online service that is directed towards or is likely to be accessed by individuals under the age of 18." §20(f) 위반 의심 시 즉시 중지 가능 | **운영 사용 불가** (Vertex로 바꿔도 같은 제한) |
| Google 생성형 AI 금지 사용 정책 | https://policies.google.com/terms/generative-ai/use-policy | 연령 조항 없음 (위 두 약관의 제한을 풀어 주지 않음) | — |
| OpenAI API | https://openai.com/policies/services-agreement/ (Effective January 1, 2026) | **§3.3(c)** 금지: "allow minors to use OpenAI Services without consent from their parent or guardian" → 보호자 동의를 조건으로 미성년자 이용 허용. End User 정의에 "students" 포함. **§4.2** 고객 콘텐츠를 서비스 개선에 쓰지 않음 | **보호자 동의 조건으로 사용 가능** |
| OpenAI 이용 정책 | https://openai.com/policies/usage-policies/ (Effective November 20, 2026) | "Keep young people safe": 18세 미만에게 부적절한 콘텐츠 노출 금지 등 | 미술 작품 피드백은 해당 없음 (프롬프트 안전 규칙 유지) |
| OpenAI 데이터 | https://developers.openai.com/api/docs/guides/your-data | API 데이터는 학습에 쓰지 않음, 오남용 감시 기록 최대 30일, 이미지 입력은 CSAM 검사·의심 시 보관 (ZDR이어도) | 처리방침에 고지 |
| Anthropic (비교) | https://support.claude.com/en/articles/9307344 | 미성년자 서비스 허용(연령 확인·안전장치·AI 고지 요건, 감사) | 대안으로 가능하나 이미지 분석 재검증 비용 때문에 이번에는 미채택 |

판단: Gemini는 **AI Studio·Vertex AI 모두** 18세 미만이 이용할 가능성이 높은 서비스에서 금지 → 운영에서 쓰지 않는다
(Gemini로 만든 합격작 분석·문구도 운영 DB에 옮기지 않는다). OpenAI는 보호자 동의가 공식 조건이므로 **만 14~17세는 보호자 확인 후**,
만 14세 미만은 국내법 법정대리인 동의 확인 방법과 OpenAI 데이터 무보관(ZDR) 승인 전까지 **차단**한다.

## 2. 국내 요건

- 개인정보 보호법 제22조의2: 만 14세 미만은 법정대리인 동의 → 확인 방법이 갖춰지기 전까지 외부 AI 기능 차단 (`AI_UNDER14_ENABLED=false`).
- 국외 이전(제28조의8): OpenAI, L.L.C.(미국) 이전 항목·목적·보관 기간을 동의 화면과 처리방침(`/policy`)에 고지, 기능별 별도 동의·철회 가능.
- 생년월은 저장하지 않고 나이 구간만 저장. 이름·학원·계정 정보는 외부로 보내지 않는다.

## 3. AI 기능별 점검

| 기능 | 처리 | 공급자·모델 | 운영 상태 |
| --- | --- | --- | --- |
| 녹음 전사 (STT) | 서버 내부 faster-whisper | 외부 전송 없음 | 유지 |
| STT 문맥 보정·강사 피드백 요약 | 외부 (FEEDBACK_SUMMARY 동의) | OpenAI `gpt-6-luna` | 유지, 14~17세 보호자 확인 |
| 성장 리포트·맞춤 연습 과제 | 외부 (GROWTH_COACHING 동의) | OpenAI | 플래그 `GROWTH_AI_ENABLED` (운영 꺼짐 유지) |
| AI 수정본 이미지 | 외부 (VISUAL_CRITIQUE 동의) | OpenAI 이미지 모델 | 유지, 14~17세 보호자 확인 |
| 실기 모의고사 합격작 비교 | 외부 (MOCK_EXAM_COMPARISON 동의) | **Gemini → OpenAI** (특징 `gpt-6.1-terra`, 글 `gpt-6-luna`) | 플래그 `MOCK_EXAM_ANALYSIS_ENABLED`, 14~17세 보호자 확인 |
| 작품 단계별·완성작 지표 | 서버 내부 OpenCV·Python 통계 | 외부 전송 없음 | 유지 |

코드 안전장치: 배포 환경에서 `AI_PROVIDER=gemini`면 요약·성장 AI 비활성(`gemini_provider_blocked`), `MOCK_EXAM_PROVIDER=gemini`면
비교 분석 비활성·클라이언트 생성 거부. Gemini 클라이언트는 개발 환경(성인 개발 데이터) 비교 실험용으로만 남긴다.

## 4. 공급자 추상화

`VisionLlm` 프로토콜 (`app/mock_exam_analysis/gemini_vision.py`) — 구현 `GeminiVisionClient`(개발 전용), `OpenAiVisionClient`
(`openai_vision.py`, Responses API·Structured Outputs·`store:false`). `build_vision(settings)`가 `MOCK_EXAM_PROVIDER`로 고른다.
작품별 분석 결과는 `analysis_version + model` 단위로 저장되어 서로 다른 모델 결과가 섞이지 않는다.

## 5. 합격작 재분석 (OpenAI)

결과·비용·Gemini 결과와의 비교는 `docs/mock-exam-analysis-v1.5.md` §8에 기록한다.

## 6. 운영 설정 (v1.6 배포)

API 서버(Render)와 Worker(GitHub Actions Variables)는 같은 값이어야 동의 판정이 일치한다. API 키는 Worker Secret에만 둔다.

| 이름 | 값 | Render | Worker (Actions var) |
| --- | --- | --- | --- |
| `AI_TEENS_ENABLED` | `true` (만 14~17세 보호자 확인 후 허용) | 사용자 설정 | `gh variable set` |
| `AI_TEEN_GUARDIAN_REQUIRED` | `true` (OpenAI §3.3(c) 보호자 동의) | 사용자 설정 | `gh variable set` |
| `AI_UNDER14_ENABLED` | `false` (설정하지 않음) | — | — |
| `MOCK_EXAM_ANALYSIS_ENABLED` | `true` | 사용자 설정 | `gh variable set` |
| `MOCK_EXAM_PROVIDER` | `openai` (코드 기본값, 워크플로 고정) | 생략 가능 | 워크플로에 고정 |
| `MOCK_EXAM_SHOW_DEMO` | `false` (다른 8개 대학 시연용 경향 숨김) | 사용자 설정 | 불필요 |
| `MOCK_EXAM_BUDGET_USD` | `3` (서비스 전체 이번 달 추정 비용 상한, 코드 기본값) | 생략 가능 | 기본 3 |
| `MOCK_EXAM_USER_DAILY_LIMIT` / `MONTHLY_LIMIT` | `3` / `30` (코드 기본값) | 생략 가능 | 기본값 |

롤백: Render·Vercel은 이전 배포로 되돌리기(Instant Rollback), 기능만 끌 때는 `MOCK_EXAM_ANALYSIS_ENABLED=false`.
DB 0018~0020은 추가 전용이라 이전 코드(0017)와 호환된다 (`ahead` 상태로 정상 동작). DB 되돌리기가 꼭 필요하면 배포 전 백업
(`artmate-backups/prod-before-0018-*.dump`)으로 복구한다.

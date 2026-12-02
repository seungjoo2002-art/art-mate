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

## 7. v1.6.1 OpenAI Under-18 API guidance 대응 (2026-12-02)

출처: https://developers.openai.com/api/docs/guides/safety-checks/under-18-api-guidance (날짜 표기 없음, 2026-12-02 열람)

| 가이드 항목 (원문 요지) | 구분 | ART MATE 구현 |
| --- | --- | --- |
| 아동 보호·개인정보 법 준수 ("must comply … COPPA") | must | 국내법: 만 14세 미만 차단(법정대리인 동의 확인 방법 미구현), 처리방침·국외 이전 고지, 기능별 동의·철회 |
| 연령에 맞는 콘텐츠 필터 ("age-appropriate content filters") | must(예시) | **신규**: 모든 AI 글 출력·입력 이미지를 `omni-moderation-latest`로 검사 → 걸리면 결과 숨김(`AI_CONTENT_FLAGGED`). 이미지: 성적·자해 분류 차단(폭력 묘사는 미술 주제일 수 있어 통과). Moderation 실패 시 결과 숨김(fail closed) |
| 모니터링·신고·고위험 대응 경로 ("monitoring and reporting mechanisms, including escalation paths") | must(예시) | **신규**: 입력 글 자해 위험 → 처리 중단(`AI_SELF_HARM_RISK`) + 상담 전화(109·1388) 안내 + 자동 안전 신고. 학생 'AI 결과 신고'(하루 10건). 운영자 `GET /admin/ai-safety-reports`·처리 완료. Worker 경고 로그 `ai safety report created` |
| 미성년자에게 AI 고지 ("age-appropriate disclosures") | must(예시) | AI 결과 아래 고지 문구(사람이 쓴 글이 아님·틀릴 수 있음·신고 가능), 동의 화면 |
| 연령 확인 ("age assurance … where required or otherwise appropriate") | 조건부 | 동의 때 생년월로 연령 구간 판정(생년월 미저장). 본인인증 기반 확인은 없음 (§8 한계) |
| 만 13세 미만(또는 디지털 동의 연령) 데이터는 ZDR 전 처리 금지 | should not | 만 14세 미만 전체 차단 (`AI_UNDER14_ENABLED=false`, ZDR 미승인) |
| OpenAI 안전 도구 활용 | should | Moderation, `safety_identifier`(사용자 ID 해시) — **신규** 텍스트·이미지 분석 요청에도 전송 |
| 최신 플래그십 모델 사용 | should | 특징 `gpt-6.1-terra`, 글 `gpt-6-luna`(저비용). 비용 때문에 권장과 다름 — 출력은 Moderation·금지 표현 검사로 보완 |

## 8. 14~17세 보호자 확인 절차와 한계

1. 학생이 동의 화면에서 생년월 입력 → 만 14~17세면 동의가 `GUARDIAN_PENDING`으로 저장, 보호자 링크(무작위 토큰, DB에는 SHA-256만, 7일 유효, 1회용) 발급.
2. 학생이 링크를 보호자에게 전달 → 보호자 화면(로그인 없음)에서 처리 내용 확인 후 이름·관계(부모/법정대리인) 입력과 동의 체크 → `guardian_confirmed_at`·이름·관계 기록. 링크는 즉시 무효.
3. 보호자 확인 전에는 외부 AI 전송 안 함(API·Worker 모두 확인). 동의 철회(마이페이지)·버전 변경·연령 구간 변경 시 이전 동의는 철회 처리(이력 보존), 대기 중 작업은 취소.

한계: 보호자 본인 확인(휴대폰·이메일 인증)이 없어 링크를 받은 사람이 보호자인지 시스템이 검증하지 못한다. 국내법상 만 14세 이상은 본인 동의로 충분하고 OpenAI 약관 §3.3(c)는 확인 방법을 정하지 않지만, 더 강한 확인이 필요하면 보호자 휴대폰 본인인증 연동을 추가해야 한다 (외부 인증 서비스 가입 필요).

## 9. 운영 검증 (2026-12-02, 테스트 계정·합성 테스트 이미지)

| 항목 | 결과 |
| --- | --- |
| 연령별 동의 판정 (운영 API) | 만 14세 미만 `UNDER_14_BLOCKED` · 14~17세 보호자 확인 전 `GUARDIAN_PENDING` → 테스트 보호자 확인 후 유효 · 보호자 링크 재사용 404 · 성인 즉시 유효 · 철회 후 `NOT_CONSENTED` |
| 실기 모의고사 2024(패션디자인)·2025(조형예술) | 응시→완성 사진→제출→비교 요청→완료(254초·298초, Worker 기동 포함)→결과 3영역 글·내부 지표/모델명/점수 없음→아카이브 연결 |
| 신고 | 학생 신고 201, 학생의 운영자 목록 접근 403 |
| 기존 기능 (`prod_smoke.py --write --stt --summary`) | 사진 업로드·글 첨삭·녹음 업로드·서버 STT(66초)·AI 요약(Moderation 통과)·작품 삭제 |
| 비용 | 합격작 비교 2회 추정 US$0.03, 요약 1회 약 US$0.001, Moderation 무료 |

관찰: 요약 결과 저장과 작품 삭제가 같은 순간에 겹치면 삭제가 1회 500으로 실패했고 재시도하면 성공했다 (경쟁 상태, 데이터 손상 없음).

## 10. v1.6.2 보호자 동의 재검토와 청소년 외부 AI 비활성화

### 10.1 현재 방식의 적정성
| 기준 | 판단 |
| --- | --- |
| 개인정보 보호법 제22조의2 (만 14세 미만 법정대리인 동의, 시행령 제17조의2 확인 방법) | 만 14세 미만은 계속 차단 — 해당 없음 |
| 국내법 만 14~17세 | 본인 동의로 처리 가능 (현재 동의 화면 충족) |
| OpenAI Services Agreement §3.3(c) "without consent from their parent or guardian" | **보호자 동의를 받았다고 볼 근거가 약함**: 링크를 받은 사람이 보호자인지 확인하지 못하고, 학생이 직접 확인할 수 있다 |
| 민법 제4조 (만 19세 성년) | 만 18세(고3 다수)는 국내법상 미성년자다. OpenAI 약관의 "minors"를 국내 성년 기준으로 볼지 미확정 → **법률 검토 필요** (현재 만 18세는 성인 구간) |

### 10.2 조치 (v1.6.2)
- **`AI_TEEN_GUARDIAN_IDENTITY_VERIFIED`(기본 false)**: 운영자가 보호자 본인 확인 방식을 갖추고 법률 검토를 마쳤다고 확인하기 전에는
  `AI_TEENS_ENABLED=true`여도 만 14~17세 외부 AI 전송을 막는다 (`TEEN_NOT_ENABLED`, 보호자 링크 발급 안 함). 이미 보호자 링크로 확인된
  동의도 막힌다. AI와 무관한 기능(작품·사진·선생님 피드백·녹음·대본·아카이브·모의고사 응시·제출)은 그대로.
- 학생 본인 계정으로 로그인한 채 보호자 확인을 하면 거절(`GUARDIAN_SELF_CONFIRM`) — 최소 방어, 본인 확인 아님.
- 화면·처리방침 문구: "보호자 본인 확인 절차를 준비 중이라 잠시 쉬고 있어요". 이메일 확인만으로 '본인 확인 완료'라고 표시하지 않는다.

### 10.3 보완 방법 검토
| 방법 | 효과 | 한계·비용 |
| --- | --- | --- |
| 보호자 이메일 인증 (학생과 다른 연락처로 1회용 링크 발송) | 학생 본인 클릭 억제, 연락처 분리·이력 | 학생이 만든 이메일이면 막지 못함 → **본인 확인 아님**. 발송 서비스 가입 필요 |
| 일회용 링크·동의 이력·철회 | 이미 구현 (7일·1회용·해시 저장, 철회 시 작업 취소·이력 보존) | — |
| **휴대폰 본인인증 (보호자 명의 확인)** | 성인 명의 확인 + 이름 일치로 보호자 확인의 근거 | 사업자 계약·심사 필요 (아래) |
| 학원(강사) 경유 서면·대면 확인 | 비용 없음 | 운영 부담, 기록 관리 필요 |

휴대폰 본인인증 도입 (조사 2026-12-02, **가입·결제 안 함**, 금액은 공개 자료·중개사 안내 기준이며 계약 전 견적 필요):

| 경로 | 비용 (공개 자료) |
| --- | --- |
| 포트원 경유 다날 휴대폰 본인인증 | 가입비 무료(포트원 경유), 월정액 5만 원(1,200건)~30만 원(7,200건) |
| 다날 직계약 | 가입비 10만 원 + 월정액 |
| NICE (가비아 연계) | 연 50만 원(1만 건)~220만 원(5만 건), 초과 건당 46~55원 |
| KG이니시스 통합본인인증 | 건당 약 40원 |
| 부트페이 | 건당 약 50원 |

구현 흐름(예상): 학생이 보호자 휴대폰 번호 입력 → 보호자가 링크에서 본인인증 → 인증 결과의 이름·생년(성인)·CI 해시만 저장 → 동의 유효.
도입 전 개인정보 처리방침에 본인인증 위탁 고지, 법률 검토 필요. 출처: blog.portone.io/authorization-payment-2,
webhosting.gabia.com/addservice/phone_confirm, bootpay.ai/pricing

## 11. v1.6.3 정리 (2026-12-03)

- 연령 구간: 민법 제4조(만 19세 성년)를 반영해 **만 14~18세 = 미성년자(TEEN)**, 만 19세 이상 = 성인. 동의서 버전을 올려 기존 성인
  동의도 한 번 다시 받는다(만 18세가 성인으로 남지 않게).
- 생년월은 처음 AI 동의 때 계정에 저장·고정(`profiles.ai_birth_year_month`, 연·월만) — 다른 값으로 바꿔 우회할 수 없다(409).
  처리방침·동의 화면에 저장 사실을 고지.
- 미성년자 동의 화면: 안내문 + 필수 체크 2개(기본 해제) → `minor_attested_at` 기록. 학생 본인 확인 기록일 뿐 보호자 동의·본인인증
  완료로 처리하지 않는다. 판단(§10 유지): 무료 수단(학생 체크·보호자 링크·이메일)으로는 보호자 동의를 실제로 확인했다고 볼 근거가
  약하고 OpenAI Under-18 guidance의 모니터링·신고 경로도 v1.6.3에서 운영 범위에서 뺐으므로, **만 14~18세 외부 AI는 비활성 유지**
  (`AI_TEEN_GUARDIAN_IDENTITY_VERIFIED=false`).
- 만 14세 미만: 개인정보 보호법 제22조의2 법정대리인 동의 확인 절차가 없으므로 **가입 자체를 받지 않는다**(가입 화면 필수 확인).
- §7의 '학생 AI 결과 신고·운영자 검토' 항목은 제외됨 — [ai-safety-operations.md](ai-safety-operations.md).

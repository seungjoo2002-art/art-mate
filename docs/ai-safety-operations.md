# AI 안전 운영 (v1.6.3 현재)

> v1.6.1~v1.6.2에 만든 **AI 전용 신고 버튼·운영자 신고 화면(`/admin/ai-safety`)·운영자 알림·관리자 계정 지정 절차는
> v1.6.3에서 운영 범위에서 제외했다** (API 404, 화면 없음). 상시 관리자 없이 운영하기로 한 결정 때문이다.

현재 안전장치와 위험 대응은 [operations-handbook.md §8](operations-handbook.md#8-ai-안전장치와-위험-대응)에 있다. 요약:

- OpenAI Moderation으로 AI 글 결과·입력 이미지·AI 수정본(생성 전·후)을 검사, 걸리면 결과를 주지 않음. 검사 실패도 결과 차단.
- 자해 위험 신호 → AI 처리 중단 + 학생에게 자살예방상담전화 109·청소년상담 1388 안내.
- 차단 기록: `ai_processing_jobs.last_error_code`(`AI_CONTENT_FLAGGED`·`AI_SELF_HARM_RISK`), Worker 로그 `ai output blocked by safety check`
  (원문·개인정보 없음). GitHub Actions `stt-worker` 실행 로그에서 확인할 수 있다.
- 학생 문의: AI 결과 아래 안내대로 선생님·소속 학원 경유.
- `ai_safety_reports` 표와 v1.6.1~v1.6.2 기록(테스트 신고 1건, 처리 완료)은 지우지 않고 보관만 한다. RLS 켬·정책 없음이라 앱 사용자는
  접근할 수 없고, DB 관리자만 조회할 수 있다. 새 행은 만들지 않는다.
- 위기 상황 연락(학원 → 보호자·학교 상담, 위급 시 112·119)은 학원 운영 절차를 따른다.

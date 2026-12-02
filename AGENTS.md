# ART MATE — 코딩 에이전트 작업 안내 (AGENTS.md, CLAUDE.md와 같은 내용)

현재 상태·운영 방법은 [docs/operations-handbook.md](docs/operations-handbook.md) 하나에 정리되어 있다. 작업 전에 먼저 읽는다.

## 꼭 지킬 것
- 운영 DB: 마이그레이션은 추가 전용, **운영 DB 먼저 적용 후 코드 배포**. 적용 전 `pg_dump` 백업. 개발 DB를 운영에 덮어쓰지 않는다.
- 로컬 실행 시 `DATABASE_URL`을 명시한다 (`backend/.env`·`.env.production`에 운영 주소가 있을 수 있음). 키·비밀번호를 출력하거나 커밋하지 않는다.
- 운영에서 Gemini를 쓰지 않는다(약관). 만 14~18세 외부 AI는 `AI_TEEN_GUARDIAN_IDENTITY_VERIFIED=false`로 막혀 있다 — 근거 없이 켜지 않는다.
- 합격작 23점 분석을 다시 돌리지 않는다(캐시 재사용). 합격작 이미지·대학 로고 원본은 Git에 올리지 않는다(공개 저장소).
- 학생 화면·학생용 API에 점수·정량 지표·모델명을 내보내지 않는다.
- 실제 미성년자 데이터로 외부 AI 테스트를 하지 않는다. 운영 점검은 테스트 계정·`[E2E]` 작품으로 하고 끝나면 정리한다.
- push·PR 병합·운영 배포는 사용자 요청이 있을 때만.

## 명령
- 백엔드: `cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest` (DB 테스트는 `TEST_DATABASE_URL`)
- 프론트: `cd frontend && npm test && npm run lint && npm run build`
- 협업 규칙: [docs/development-guide.md](docs/development-guide.md)

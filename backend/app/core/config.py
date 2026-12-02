"""애플리케이션 설정.

모든 환경변수는 이 모듈의 `Settings` 하나로 읽는다. 다른 모듈은 `os.environ`을 직접 읽지 말고
`get_settings()`(또는 FastAPI 의존성으로 주입된 Settings)를 사용한다.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import AnyHttpUrl, Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

Environment = Literal["development", "test", "staging", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
LogFormat = Literal["json", "text"]

# 운영 성격의 환경: DEBUG 금지, CORS 와일드카드 금지, API 문서 기본 비공개
DEPLOYED_ENVIRONMENTS: frozenset[str] = frozenset({"staging", "production"})

# 작품 사진으로 허용할 수 있는 이미지 형식 (실제 바이트 검증은 app/services/images.py)
SUPPORTED_IMAGE_TYPES: frozenset[str] = frozenset({"image/jpeg", "image/png", "image/webp"})

# 피드백 녹음으로 허용할 수 있는 오디오 형식 (실제 바이트 검증은 app/services/audio.py)
SUPPORTED_AUDIO_TYPES: frozenset[str] = frozenset(
    {"audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/wav"}
)

# Supabase Supavisor transaction pooler 기본 포트 (prepared statement 미지원)
SUPABASE_TRANSACTION_POOLER_PORT = 6543


class ConfigurationError(RuntimeError):
    """환경변수가 없거나 잘못되었을 때 발생한다. 메시지에 비밀값은 포함하지 않는다."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        # `DATABASE_URL=` 처럼 빈 값은 "미설정"(기본값)으로 취급한다.
        env_ignore_empty=True,
    )

    # --- Application -------------------------------------------------------
    app_name: str = "ART MATE API"
    app_version: str = "0.1.0"
    app_env: Environment = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    # None이면 환경에 따라 자동 결정 (staging/production에서는 비공개)
    docs_enabled: bool | None = None

    # --- Database ----------------------------------------------------------
    database_url: SecretStr | None = None
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)
    db_pool_timeout: float = Field(default=10.0, gt=0)
    db_pool_recycle: int = Field(default=1800, ge=-1)
    db_connect_timeout: float = Field(default=5.0, gt=0)
    db_health_timeout: float = Field(default=3.0, gt=0)
    # None이면 포트 6543(transaction pooler)일 때 자동으로 prepared statement를 끈다.
    db_disable_prepared_statements: bool | None = None

    # --- Supabase Auth ------------------------------------------------------
    # 프로젝트 URL (https://<ref>.supabase.co). JWT 발급자(iss)와 JWKS 주소를 여기서 만든다.
    # 비어 있으면 보호 API는 모두 401(AUTH_NOT_CONFIGURED)로 거부된다 (fail-closed).
    supabase_url: AnyHttpUrl | None = None
    # 공개 키. v0.4부터 Storage API 호출의 apikey 헤더로 사용한다 (권한은 사용자 토큰으로 판단).
    # service_role 키는 두지 않는다.
    supabase_anon_key: SecretStr | None = None
    auth_jwt_audience: str = "authenticated"
    auth_jwt_leeway_seconds: int = Field(default=10, ge=0, le=60)
    auth_jwks_cache_seconds: int = Field(default=600, ge=60, le=86400)

    # --- Supabase Storage (v0.4 작품 사진) -----------------------------------
    # 비공개 버킷 이름. backend/supabase/storage-setup.sql 과 같아야 한다.
    storage_bucket: str = Field(default="artworks", pattern=r"^[a-z0-9][a-z0-9_-]{1,62}$")
    storage_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    # 사진 조회용 Signed URL 만료 (초)
    storage_signed_url_seconds: int = Field(default=300, ge=30, le=3600)
    # 업로드 요청 후 완료 처리까지 허용 시간 (초). Supabase signed upload URL 유효시간(2시간) 이하
    artwork_upload_ttl_seconds: int = Field(default=3600, ge=60, le=7200)
    artwork_max_upload_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    # 허용 MIME 타입 (쉼표 구분). 지원: image/jpeg, image/png, image/webp
    artwork_allowed_content_types: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["image/jpeg", "image/png", "image/webp"]
    )
    # v0.9.8 단계 타임라인: 한 단계에 여러 장 (피드백 전후 사진 포함)
    artwork_max_photos_per_stage: int = Field(default=30, ge=1, le=100)
    # v0.9.7 피드백 반영 수정 사진 (단계별 상한)
    artwork_max_revision_photos_per_stage: int = Field(default=20, ge=1, le=100)
    # v1.1 원본 제시물 사진 (작품당, 모든 단계 공통). 형식·크기 제한은 작품 사진과 같다
    artwork_max_reference_photos: int = Field(default=5, ge=1, le=20)
    # 디컴프레션 폭탄 방지: 이미지 최대 픽셀 수
    artwork_max_image_pixels: int = Field(default=50_000_000, ge=1_000_000, le=200_000_000)

    # --- 피드백 녹음 (v0.5) -------------------------------------------------
    # 비공개 오디오 버킷. backend/supabase/storage-setup.sql 과 같아야 한다.
    recording_bucket: str = Field(default="feedback-audio", pattern=r"^[a-z0-9][a-z0-9_-]{1,62}$")
    recording_upload_ttl_seconds: int = Field(default=3600, ge=60, le=7200)
    recording_max_upload_bytes: int = Field(default=25 * 1024 * 1024, ge=1024, le=100 * 1024 * 1024)
    recording_max_duration_seconds: int = Field(default=1200, ge=10, le=7200)
    # 허용 MIME 타입 (쉼표 구분). 지원: audio/webm, audio/ogg, audio/mp4, audio/mpeg, audio/wav
    recording_allowed_content_types: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: sorted(SUPPORTED_AUDIO_TYPES)
    )
    recording_max_per_artwork: int = Field(default=20, ge=1, le=100)
    # v0.9 음성 원본 보관 기간 (일). 지나면 음성 파일만 삭제하고 전사·첨삭은 남긴다. 0 = 무기한
    recording_audio_retention_days: int = Field(default=180, ge=0, le=3650)
    # 현재 녹음 동의서 버전. 바꾸면 학생은 새 버전에 다시 동의해야 녹음할 수 있다.
    recording_consent_version: str = Field(
        default="2026-11-v1", min_length=1, max_length=20, pattern=r"^[A-Za-z0-9._-]+$"
    )

    # --- AI 첨삭 처리 (v0.6) ------------------------------------------------
    # 기본은 모두 꺼짐: 켜지 않으면 API가 전사·요약 요청을 503으로 거부한다 (비용·개인정보 보호).
    # 실제 처리는 별도 Worker 프로세스(`python -m app.worker`)가 DB 작업 큐에서 가져가 실행한다.
    stt_enabled: bool = False
    # faster-whisper 모델 (tiny/base/small/medium/large-v3 또는 로컬 경로). CPU 기본 small + int8
    stt_model: str = Field(default="small", min_length=1, max_length=200)
    stt_device: Literal["cpu", "cuda", "auto"] = "cpu"
    stt_compute_type: str = Field(default="int8", pattern=r"^[a-z0-9_]+$")
    # 0이면 CTranslate2 기본값 (가용 코어 수)
    stt_cpu_threads: int = Field(default=0, ge=0, le=64)
    # 1 = greedy (CPU 비용 최소). 정확도가 부족하면 3~5로 올린다
    stt_beam_size: int = Field(default=1, ge=1, le=10)
    stt_language: str = Field(default="ko", pattern=r"^[a-z]{2}$")
    # 모델 다운로드 위치 (Worker 디스크·볼륨). 비우면 HuggingFace 기본 캐시
    stt_model_dir: str | None = None
    # 녹음 길이 상한(RECORDING_MAX_DURATION_SECONDS)과 별도로 전사 처리 상한
    stt_max_audio_seconds: int = Field(default=1200, ge=10, le=7200)
    # 전사 1건 처리 제한 시간 (구간 단위로 확인해 넘으면 중단 → 재시도)
    stt_timeout_seconds: int = Field(default=1800, ge=30, le=10800)
    # Worker가 음성을 내려받을 Signed URL 유효시간.
    # 요청한 사용자 토큰으로 발급한다 (service_role 미사용)
    # 24시간: GitHub Actions 예약 실행은 실제로 6~7시간씩 밀린 기록이 있어(2026-11-11)
    # 6시간이면 Worker가 받기 전에 만료(SOURCE_URL_EXPIRED)됐다
    stt_source_url_seconds: int = Field(default=86400, ge=600, le=86400)
    # 기기 전사 중 만들어 두는 "백업" 서버 전사 작업의 최대 지연 (요청값 상한)
    stt_max_defer_seconds: int = Field(default=3600, ge=0, le=21600)
    # v1.2 미술 용어 힌트 (faster-whisper hotwords·initial_prompt, 서버 내부 처리라 추가 비용 없음)
    stt_vocabulary_hints: bool = True
    # v1.2 STT 문맥 보정: 녹음 첨삭을 요약하기 전에 같은 LLM으로 오인식만 고친 전사를
    # 별도 행으로 저장 (원본 보존). 요약과 같은 동의·같은 제공자.
    # 실패하면 원본 전사로 요약을 계속한다
    stt_context_correction_enabled: bool = True

    # --- Worker 즉시 실행 (GitHub Actions workflow_dispatch) ------------------
    # 작업을 큐에 넣으면 stt-worker 워크플로를 바로 실행 요청한다 (예약 실행 15분 주기는 실제로
    # 수 시간씩 밀림). 토큰이 없으면 아무것도 하지 않고 예약 실행만 쓴다.
    # 토큰: 이 저장소 하나에 Actions: Read and write 권한만 준 fine-grained PAT
    worker_dispatch_token: SecretStr | None = None
    worker_dispatch_repo: str = Field(
        default="seungjoo2002-art/art-mate", pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$"
    )
    worker_dispatch_workflow: str = Field(default="stt-worker.yml", pattern=r"^[A-Za-z0-9_.-]+$")
    worker_dispatch_ref: str = Field(default="main", min_length=1, max_length=100)
    # 같은 API 프로세스에서 이 간격 안의 요청은 한 번으로 합친다 (실행 중인 Worker가 함께 처리)
    worker_dispatch_min_interval_seconds: int = Field(default=30, ge=0, le=3600)
    # 오래 대기한 작업 재요청 (v0.9.6): 실행 시각이 이 시간 넘게 지난 작업이 있으면
    worker_stale_after_seconds: int = Field(default=120, ge=30, le=86400)
    # 같은 프로세스에서 재요청 간격 (상태 확인이 자주 와도 이 간격에 한 번)
    worker_redispatch_interval_seconds: int = Field(default=600, ge=60, le=86400)
    # API 서버 주기 점검 간격 (0 = 끔). Render Free는 쉬는 동안 멈추고, 요청이 오면 다시 돈다
    worker_sweep_interval_seconds: int = Field(default=300, ge=0, le=86400)

    ai_summary_enabled: bool = False
    # 운영자 확인 (배포 환경 필수, v0.9.5):
    #  - Gemini 유료 등급 (입력이 모델 개선에 쓰이지 않음)
    #  - 제공자 약관(연령 조항 포함)과 학생·보호자 동의 범위 검토 완료
    # false면 배포 환경에서는 AI_SUMMARY_ENABLED 등이 켜져 있어도 외부 AI로 보내지 않는다
    ai_provider_terms_confirmed: bool = False
    # 요약을 만드는 외부 AI (v0.9.6). openai(기본) | gemini. 동의는 제공자별로 받는다
    ai_provider: Literal["openai", "gemini"] = "openai"
    # 운영자 승인: OpenAI 데이터 무보관(ZDR)이 이 조직에 승인·적용됨. false면 만 13세 미만 학생의
    # 전사문은 보호자 동의가 있어도 보내지 않는다 (OpenAI Under-18 guidance)
    ai_zdr_approved: bool = False
    # --- 연령별 외부 AI 전송 허용 (운영자 승인, 모두 기본 false) -------------------
    # 만 14~17세: 본인 동의(국내법) + OpenAI 미성년자 보호조치 확인 후 true
    ai_teens_enabled: bool = False
    # 만 14~17세에도 보호자 확인을 요구 (OpenAI 비즈니스 약관이 보호자 허락을 요구하는 것으로
    # 확인되면 true). 국내법상으로는 만 14세 이상 본인 동의 가능
    ai_teen_guardian_required: bool = False
    # v1.6.2 운영자 확인: 보호자(법정대리인) 본인 확인 방식(예: 휴대폰 본인인증)이 갖춰져
    # 법률 검토를 마침. false면 AI_TEENS_ENABLED가 켜져 있어도 만 14~17세 외부 AI 전송을 막는다
    # (지금 보호자 링크는 받은 사람이 보호자인지 확인 못 함, docs/ai-provider-minors-v1.6.md §10)
    ai_teen_guardian_identity_verified: bool = False
    # 만 14세 미만: 법정대리인 동의 확인 방법(시행령 제17조의2) 충족 + ZDR 승인 후에만 true
    ai_under14_enabled: bool = False

    # --- OpenAI (Worker 전용, 키는 GitHub Actions Secret에만) -------------------
    openai_api_key: SecretStr | None = None
    # 공식 모델 페이지에서 확인한 ID만 (2026-11): gpt-6.1-terra(기본), gpt-6-luna(저비용)
    openai_model: Literal["gpt-6.1-terra", "gpt-6-luna"] = "gpt-6.1-terra"
    openai_api_base: AnyHttpUrl = AnyHttpUrl("https://api.openai.com/v1")
    openai_timeout_seconds: float = Field(default=90.0, gt=0, le=300)
    # 추론 토큰도 출력으로 과금 → 근거 있는 요약에는 낮게 (모델 기본값은 medium)
    openai_reasoning_effort: Literal["none", "low", "medium", "high"] = "low"
    # 추론 토큰 포함 출력 상한
    openai_max_output_tokens: int = Field(default=8192, ge=512, le=32768)

    # Gemini API 키 (Worker 전용).
    # 무료 등급은 입력이 모델 개선에 쓰일 수 있으므로 유료 등급 키만 사용
    gemini_api_key: SecretStr | None = None
    gemini_model: str = Field(default="gemini-3.1-flash-lite", pattern=r"^[a-z0-9.-]+$")
    gemini_api_base: AnyHttpUrl = AnyHttpUrl("https://generativelanguage.googleapis.com/v1beta")
    gemini_timeout_seconds: float = Field(default=60.0, gt=0, le=300)
    gemini_max_output_tokens: int = Field(default=4096, ge=256, le=32768)
    # 한 번에 보내는 전사문 최대 글자 수 (넘으면 요약 실패 처리)
    ai_max_transcript_chars: int = Field(default=30000, ge=1000, le=200000)
    # 학생 1명이 하루(Asia/Seoul)에 요청할 수 있는 AI 요약 수 (무료 한도·남용 방지). 0 = 제한 없음
    ai_summary_daily_limit: int = Field(default=20, ge=0, le=1000)
    # 외부 AI 전송 동의서 버전. 바꾸면 학생은 새 버전에 다시 동의해야 AI 요약을 요청할 수 있다
    # v2 (v0.9.6): 제공자 OpenAI, 연령 확인, 미성년자 보호자 동의
    ai_consent_version: str = Field(
        default="2026-12-ai-v3", min_length=1, max_length=20, pattern=r"^[A-Za-z0-9._-]+$"
    )

    # --- AI 시각적 첨삭 (v1.3, AI 수정본) ------------------------------------
    # 학생이 고른 작품 사진 + 기존 AI 첨삭 정리의 개선사항을 OpenAI 이미지 수정 API로 보내
    # 학습용 수정 예시를 만든다. 기본 꺼짐. 배포 환경에서는 운영자 확인(아래 두 값)도 필요하다.
    image_edit_enabled: bool = False
    # 운영자 확인: 작품 이미지 외부 전송 동의서·개인정보 처리방침 갱신·법률 검토 완료 (배포 환경
    # 필수)
    image_edit_operator_confirmed: bool = False
    # 모델 ID는 이 기본값 한 곳에만 둔다 (환경변수로 변경). 공식 문서 확인(2026-11):
    # gpt-image-2.5-flare / gpt-image-2.5-sunburst 모두 /v1/images/edits 지원·ZDR 호환 목록 포함
    image_edit_model: str = Field(
        default="gpt-image-2.5-flare", pattern=r"^[a-z0-9][a-z0-9._-]{1,63}$"
    )
    image_edit_quality: Literal["low", "medium", "high", "xhigh", "max", "auto"] = "medium"
    # "match": 원본 비율에 가까운 지원 크기(1024x1536·1536x1024·1024x1024), "auto", 또는
    # "1024x1536" 형식
    image_edit_size: str = Field(default="match", pattern=r"^(match|auto|\d{3,4}x\d{3,4})$")
    image_edit_output_format: Literal["jpeg", "png", "webp"] = "jpeg"
    # jpeg·webp 압축 품질 (0~100)
    image_edit_output_compression: int = Field(default=90, ge=50, le=100)
    # 모델로 보내기 전 원본 긴 변 상한 (입력 이미지 토큰·비용 관리, 비율 유지)
    image_edit_max_input_px: int = Field(default=1536, ge=512, le=4096)
    # 공식 문서: "복잡한 프롬프트는 최대 2분". 응답 대기(읽기) 시간 초과는 처리 여부가 불분명하므로
    # 자동 재호출하지 않는다
    image_edit_timeout_seconds: float = Field(default=240.0, ge=30, le=600)
    # 자동 재시도 포함 최대 시도 수 (일시적 오류만 재시도: 전송 전 연결 실패·429 rate limit·5xx)
    image_edit_max_attempts: int = Field(default=2, ge=1, le=3)
    # 사용자별 생성 한도 (Asia/Seoul 기준 일·월, 0 = 제한 없음). 재사용은 차감하지 않는다
    image_edit_daily_limit: int = Field(default=3, ge=0, le=1000)
    image_edit_monthly_limit: int = Field(default=20, ge=0, le=10000)
    # 서비스 전체 한도 (0 = 제한 없음): 하루 생성 수, 월 예상 비용(USD)
    image_edit_service_daily_limit: int = Field(default=30, ge=0, le=100000)
    image_edit_service_monthly_budget_usd: float = Field(default=10.0, ge=0, le=100000)
    # 예상 비용 계산 단가 (USD / 1M 토큰, 공식 가격표 2026-11 gpt-image-2.5)
    image_edit_price_text_input: float = Field(default=5.0, ge=0)
    image_edit_price_image_input: float = Field(default=8.0, ge=0)
    image_edit_price_image_output: float = Field(default=30.0, ge=0)
    # 한도 확인·진행 중 예산 계산에 쓰는 1회 예상 비용 (실측 후 조정)
    image_edit_estimated_cost_usd: float = Field(default=0.12, ge=0, le=10)
    # Worker가 원본 사진을 받을 Signed URL 유효시간 (요청 사용자 토큰으로 발급)
    image_edit_source_url_seconds: int = Field(default=86400, ge=600, le=86400)
    # AI 수정본 비공개 버킷 (storage-setup.sql 과 같아야 한다)
    image_edit_bucket: str = Field(default="ai-revisions", pattern=r"^[a-z0-9][a-z0-9_-]{1,62}$")
    # Worker 결과(DB 임시 저장)를 학생이 이 기간 안에 열지 않으면 임시 이미지를 지우고 만료 처리
    image_edit_staging_retention_days: int = Field(default=14, ge=1, le=90)
    # 결과 이미지 최대 크기 (DB 임시 저장 상한)
    image_edit_max_result_bytes: int = Field(
        default=8 * 1024 * 1024, ge=256 * 1024, le=20 * 1024 * 1024
    )
    # 작품 이미지 외부 전송 동의서 버전 (첨삭 요약·성장 분석 동의와 별개)
    ai_visual_consent_version: str = Field(
        default="2026-12-visual-v2", min_length=1, max_length=20, pattern=r"^[A-Za-z0-9._-]+$"
    )
    # OpenAI 문서상 ZDR 호환 이미지 모델 (2026-11 확인). 만 14세 미만은 이 목록의 모델 +
    # AI_ZDR_APPROVED(조직에 ZDR이 실제로 승인·적용됨)일 때만 허용
    image_edit_zdr_models: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "gpt-image-2.5-flare",
            "gpt-image-2.5-flare-2026-09-08",
            "gpt-image-2.5-sunburst",
            "gpt-image-2.5-sunburst-2026-09-08",
        ]
    )

    # --- 실기 모의고사 (v1.4) ------------------------------------------------
    # 합격작 비교 분석(Gemini·OpenCV). 1단계에서는 구현·호출 없음 → 항상 꺼짐으로 응답한다.
    # 켜려면 분석 구현 + 작품 이미지 외부 전송 동의·미성년자 보호 절차가 먼저 필요하다
    mock_exam_analysis_enabled: bool = False
    # DEMO(시연용 임시) 대학·실기고사를 학생 목록에 보여 줄지. 실제 데이터가 들어오면 끈다
    mock_exam_show_demo: bool = True

    # --- 실기 모의고사 합격작 비교 분석 (v1.5, Gemini + OpenCV + 자체 통계) ----------------
    # 분석 버전: 바꾸면 합격작·학생 분석을 다시 만든다 (같은 버전·이미지·모델이면 다시 호출하지
    # 않음)
    mock_exam_analysis_version: str = Field(
        default="v1.5.0", min_length=1, max_length=40, pattern=r"^[A-Za-z0-9._-]+$"
    )
    # v1.6 분석 공급자. Gemini API·Vertex AI 약관은 18세 미만이 이용할 가능성이 높은
    # 서비스에서 사용을
    # 금지하므로 운영 기본값은 openai (OpenAI는 보호자 동의를 조건으로 미성년자 이용 허용, §3.3(c))
    mock_exam_provider: Literal["openai", "gemini"] = "openai"
    mock_exam_openai_reasoning_effort: Literal["none", "low", "medium", "high"] = "low"
    # 학생별 요청 한도 (비교 분석 요청 수, 실패한 요청 포함) — 남용·비용 방지
    mock_exam_user_daily_limit: int = Field(default=3, ge=0, le=100)
    mock_exam_user_monthly_limit: int = Field(default=30, ge=0, le=1000)
    # v1.6.2 API 서버에서 바로 분석 (GitHub Actions 시작 대기 제거).
    # 켜려면 API 서버에도 OPENAI_API_KEY 필요
    mock_exam_inline_on_api: bool = False
    # 역할별 모델 ID (빈 값이면 공급자 기본)
    # openai: 특징=gpt-6.1-terra, 글=gpt-6-luna / gemini: GEMINI_MODEL
    mock_exam_accepted_model: str = Field(default="", pattern=r"^[a-z0-9.-]*$")
    mock_exam_student_model: str = Field(default="", pattern=r"^[a-z0-9.-]*$")
    mock_exam_feedback_model: str = Field(default="", pattern=r"^[a-z0-9.-]*$")
    mock_exam_trend_model: str = Field(default="", pattern=r"^[a-z0-9.-]*$")
    mock_exam_gemini_timeout_seconds: float = Field(default=180.0, gt=0, le=600)
    # Gemini 키 등급. free(무료 할당량): 입력이 Google 제품 개선에 쓰일 수 있어 free_tier_allowed
    # 합격작만 보내고
    # 실제 학생 작품은 보내지 않는다. 할당량이 끝나면 멈추고(유료로 바꾸지 않음) 다음 실행에서 이어
    # 간다
    mock_exam_gemini_tier: Literal["free", "paid"] = "paid"
    # 호출 사이 최소 간격 (초, 무료 등급 분당 한도 대응)
    mock_exam_min_call_interval_seconds: float = Field(default=0.0, ge=0, le=120)
    # 합격작 분석 동시 호출 수 (유료 등급 분당 한도 안에서). 1이면 순서대로
    mock_exam_concurrency: int = Field(default=1, ge=1, le=16)
    # OpenCV 지표를 Gemini 지시문에 보조 정보로 넣을지. 2026-12-02 실제 비교(합격작 4장 x 2회)에서
    # 넣으면
    # 작품 간 구분력·촬영 변화 안정성이 조금 낮아져 기본은 끔 (지표는 품질·분포·학생 비교에 계속
    # 사용)
    mock_exam_prompt_metrics: bool = False
    mock_exam_max_output_tokens: int = Field(default=12000, ge=1024, le=65536)
    # Gemini 3 사고 수준 (빈 값 = 모델 기본, low = 빠르고 토큰 적음). 무료 등급 지연·시간 초과 대응
    mock_exam_thinking_level: Literal["", "low", "high"] = ""
    # 공통 특징 기준 (검증된 합격 기준이 아니라 초기 설정값): 관찰 비율·최소 관찰 작품 수
    mock_exam_common_min_ratio: float = Field(default=0.6, gt=0, le=1)
    mock_exam_common_min_works: int = Field(default=3, ge=1, le=100)
    # 두 학년도 공통 특징: 각 학년도에서 이 비율 이상 (학년도별 표본 수 차이를 같은 비중으로 봄)
    mock_exam_trend_min_ratio: float = Field(default=0.5, gt=0, le=1)
    # 외부 AI 추정 비용 상한 (USD, 이번 달·현재 공급자 합계). 넘으면 새 호출을 하지 않는다
    mock_exam_budget_usd: float = Field(default=3.0, ge=0, le=1000)
    # 분석용 이미지 긴 변 (px). 원본은 그대로 두고 분석 사본만 줄인다
    mock_exam_analysis_max_side: int = Field(default=1600, ge=512, le=4096)
    # 합격작 원본·분석본 비공개 저장 위치 (로컬 파일 저장소, git 제외)
    mock_exam_private_dir: str = "data/mock_exam/private/store"
    # Gemini API 추가 약관은 만 18세 미만이 이용할 가능성이 높은 서비스를 금지한다 → 기본은 성인만.
    # 법률 검토로 허용 근거가 확인된 경우에만 운영자가 켠다
    mock_exam_gemini_minors_allowed: bool = False
    # 학생 작품 합격작 비교 동의서 버전 (Gemini 전송, 다른 AI 동의와 별개)
    ai_mock_exam_consent_version: str = Field(
        default="2026-12-mock-v2", min_length=1, max_length=20, pattern=r"^[A-Za-z0-9._-]+$"
    )

    # --- AI 첨삭 학습 데이터셋 (v0.9.8) --------------------------------------
    # AI 학습 활용 동의서 버전 (AI 요약 동의와 별개). 바꾸면 다시 동의해야 학습 데이터에 포함된다
    dataset_consent_version: str = Field(
        default="2026-11-ds-v1", min_length=1, max_length=20, pattern=r"^[A-Za-z0-9._-]+$"
    )
    # 학습 데이터 내보내기용 가명 처리 키 (HMAC). 없으면 내보내기(샘플)는 꺼지고 통계만 볼 수 있다
    dataset_pseudonym_key: SecretStr | None = None

    # --- 성장 코치 (v0.7) ----------------------------------------------------
    # 성장 리포트 설명문·AI 연습 과제 (Gemini). 통계·규칙 기반 추천은 이 설정과 무관하게 동작
    growth_ai_enabled: bool = False
    # 성장 분석 목적의 외부 AI 전송 동의서 버전 (첨삭 요약 동의와 별개)
    ai_growth_consent_version: str = Field(
        default="2026-12-growth-v3", min_length=1, max_length=20, pattern=r"^[A-Za-z0-9._-]+$"
    )
    # 분석 대상(승인된 첨삭이 있는) 작품이 이보다 적으면 INSUFFICIENT_DATA
    growth_min_artworks: int = Field(default=3, ge=1, le=50)
    # '최근 N개 작품' 비교 구간 크기
    growth_recent_window: int = Field(default=5, ge=2, le=50)
    # 한 번에 만드는 추천 과제 수 (약점 카테고리당 1개)
    growth_max_recommendations: int = Field(default=3, ge=1, le=10)
    # v1.2 홈 브리핑: 데이터가 바뀌어 AI 설명문이 오래됐으면 브리핑 조회 때
    # 리포트 설명문을 다시 요청
    # (성장 AI 켜짐 + 동의 있을 때만, 같은 데이터는 dedupe로 1번). 너무 잦은 갱신을 막는 최소 간격
    growth_briefing_auto_refresh: bool = True
    growth_briefing_refresh_minutes: int = Field(default=360, ge=10, le=10080)

    # --- 참고작·커뮤니티 (v0.8) ---------------------------------------------
    # 공유용 파생 이미지 비공개 버킷 (원본 버킷과 분리). storage-setup.sql 과 같아야 한다
    shared_bucket: str = Field(default="shared-artworks", pattern=r"^[a-z0-9][a-z0-9_-]{1,62}$")
    # 파생 이미지 긴 변 최대 픽셀 (원본 해상도·EXIF를 공유하지 않는다)
    shared_image_max_px: int = Field(default=1600, ge=320, le=4096)
    shared_image_quality: int = Field(default=82, ge=50, le=95)
    # 작품 공유 동의서 버전 (커뮤니티·참고작 공통)
    sharing_consent_version: str = Field(
        default="2026-11-share-v1", min_length=1, max_length=20, pattern=r"^[A-Za-z0-9._-]+$"
    )
    reference_per_weakness: int = Field(default=3, ge=1, le=10)
    reference_max_results: int = Field(default=9, ge=1, le=30)
    # 남용 방지 (사용자별, DB 기준이라 서버 여러 대에서도 동일)
    community_posts_per_day: int = Field(default=10, ge=1, le=100)
    community_comments_per_10min: int = Field(default=20, ge=1, le=200)
    community_reports_per_day: int = Field(default=20, ge=1, le=200)
    # 서로 다른 사용자의 미처리 신고가 이 수에 도달하면 자동 숨김 (관리자 검토 대기)
    community_auto_hide_reports: int = Field(default=3, ge=2, le=100)

    # 작업 큐·Worker
    job_max_attempts: int = Field(default=3, ge=1, le=10)
    # Worker가 작업을 잡고 있는 동안 주기적으로 연장. 만료되면 다른 Worker가 회수(서버 재시작 복구)
    job_lease_seconds: int = Field(default=300, ge=30, le=3600)
    job_retry_base_seconds: int = Field(default=30, ge=1, le=3600)
    worker_poll_seconds: float = Field(default=5.0, gt=0, le=300)
    # v1.6.2 일괄 실행에서 동시에 처리할 작업 수 (AI 호출 대기가 대부분 — 음성 변환은 항상 하나씩)
    worker_parallel_jobs: int = Field(default=1, ge=1, le=4)
    # v0.9 Worker 정기 작업 간격 (음성 보관 기간 정리·미완료 과제 알림·목표 확인 알림)
    worker_maintenance_seconds: int = Field(default=3600, ge=60, le=86400)

    # --- HTTP --------------------------------------------------------------
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # --- Logging -----------------------------------------------------------
    log_level: LogLevel = "INFO"
    # None이면 development/test는 text, 그 외에는 json
    log_format: LogFormat | None = None

    # ------------------------------------------------------------------ validators

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @field_validator("api_v1_prefix")
    @classmethod
    def _validate_prefix(cls, value: str) -> str:
        if not value.startswith("/") or value.endswith("/") or len(value) < 2:
            raise ValueError("'/'로 시작하고 '/'로 끝나지 않아야 합니다 (예: /api/v1)")
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_cors_origins(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.split(",")
        if isinstance(value, list | tuple):
            origins = [str(item).strip().rstrip("/") for item in value]
            origins = [origin for origin in origins if origin]
            for origin in origins:
                if origin != "*" and not origin.startswith(("http://", "https://")):
                    raise ValueError(
                        f"'{origin}'은(는) 올바른 Origin이 아닙니다. "
                        "http:// 또는 https:// 로 시작해야 합니다"
                    )
            return origins
        return value

    @field_validator("image_edit_zdr_models", mode="before")
    @classmethod
    def _split_models(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("artwork_allowed_content_types", mode="before")
    @classmethod
    def _split_content_types(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.split(",")
        if isinstance(value, list | tuple):
            types = [str(item).strip().lower() for item in value if str(item).strip()]
            unsupported = sorted(set(types) - SUPPORTED_IMAGE_TYPES)
            if unsupported:
                raise ValueError(
                    f"지원하지 않는 이미지 형식입니다: {', '.join(unsupported)} "
                    f"(지원: {', '.join(sorted(SUPPORTED_IMAGE_TYPES))})"
                )
            if not types:
                raise ValueError("허용 이미지 형식이 비어 있습니다")
            return types
        return value

    @field_validator("recording_allowed_content_types", mode="before")
    @classmethod
    def _split_audio_types(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.split(",")
        if isinstance(value, list | tuple):
            types = [str(item).strip().lower() for item in value if str(item).strip()]
            unsupported = sorted(set(types) - SUPPORTED_AUDIO_TYPES)
            if unsupported:
                raise ValueError(
                    f"지원하지 않는 오디오 형식입니다: {', '.join(unsupported)} "
                    f"(지원: {', '.join(sorted(SUPPORTED_AUDIO_TYPES))})"
                )
            if not types:
                raise ValueError("허용 오디오 형식이 비어 있습니다")
            return types
        return value

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalize_database_url(cls, value: object) -> object:
        raw = value.get_secret_value() if isinstance(value, SecretStr) else value
        if raw is None or not isinstance(raw, str):
            return value
        raw = raw.strip()
        if not raw:
            return None
        try:
            url = make_url(raw)
        except ArgumentError:
            # 원본 값(비밀번호 포함 가능)은 메시지에 넣지 않는다.
            raise ValueError("DATABASE_URL 형식을 해석할 수 없습니다") from None

        if url.drivername in {"postgres", "postgresql", "postgresql+asyncpg"}:
            url = url.set(drivername="postgresql+asyncpg")
        else:
            raise ValueError(
                "PostgreSQL URL이어야 합니다 (postgresql:// 또는 postgresql+asyncpg://)"
            )

        # Supabase 대시보드의 `?sslmode=require`는 asyncpg에서 `ssl=require`로 받는다.
        if "sslmode" in url.query:
            query = dict(url.query)
            query.setdefault("ssl", query.pop("sslmode"))
            url = url.set(query=query)
        return SecretStr(url.render_as_string(hide_password=False))

    @model_validator(mode="after")
    def _validate_environment_rules(self) -> Settings:
        if self.app_env in DEPLOYED_ENVIRONMENTS:
            if self.debug:
                raise ValueError(f"APP_ENV={self.app_env}에서는 DEBUG=false 여야 합니다")
            if "*" in self.cors_origins:
                raise ValueError(
                    f"APP_ENV={self.app_env}에서는 CORS_ORIGINS에 '*'를 사용할 수 없습니다. "
                    "허용할 Origin을 명시하세요"
                )
        if self.app_env == "production" and self.database_url is None:
            raise ValueError("APP_ENV=production에서는 DATABASE_URL이 필요합니다")
        return self

    # ------------------------------------------------------------------ derived values

    @property
    def is_deployed(self) -> bool:
        return self.app_env in DEPLOYED_ENVIRONMENTS

    @property
    def mock_exam_show_test_catalog(self) -> bool:
        """실기 모의고사 테스트 전용 대학(slug `test-…`, 예: 가상의 ART MATE 테스트대학교)을
        보여 줄지. development/test에서만 보이고 staging/production에서는 항상 숨긴다."""
        return self.app_env in {"development", "test"}

    @property
    def api_docs_enabled(self) -> bool:
        if self.docs_enabled is not None:
            return self.docs_enabled
        return not self.is_deployed

    @property
    def effective_log_format(self) -> LogFormat:
        if self.log_format is not None:
            return self.log_format
        return "text" if self.app_env in {"development", "test"} else "json"

    @property
    def auth_configured(self) -> bool:
        return self.supabase_url is not None

    @property
    def supabase_base_url(self) -> str | None:
        return str(self.supabase_url).rstrip("/") if self.supabase_url else None

    @property
    def auth_jwt_issuer(self) -> str | None:
        base = self.supabase_base_url
        return f"{base}/auth/v1" if base else None

    @property
    def auth_jwks_url(self) -> str | None:
        base = self.supabase_base_url
        return f"{base}/auth/v1/.well-known/jwks.json" if base else None

    @property
    def storage_configured(self) -> bool:
        """Storage API 호출에는 프로젝트 URL과 공개 anon(publishable) 키가 필요하다."""
        return self.supabase_url is not None and self.supabase_anon_key is not None

    @property
    def storage_api_url(self) -> str | None:
        base = self.supabase_base_url
        return f"{base}/storage/v1" if base else None

    @property
    def ai_terms_blocked(self) -> bool:
        """배포 환경에서 운영자 확인(AI_PROVIDER_TERMS_CONFIRMED) 없이 외부 AI를 켜려 함."""
        return self.is_deployed and not self.ai_provider_terms_confirmed

    def mock_exam_model(self, role: str) -> str:
        """역할별 모델 (accepted / student / feedback / trend). 비어 있으면 공급자 기본."""
        value = getattr(self, f"mock_exam_{role}_model")
        if value:
            return value
        if self.mock_exam_provider == "openai":
            return "gpt-6.1-terra" if role in ("accepted", "student") else "gpt-6-luna"
        return self.gemini_model

    @property
    def mock_exam_provider_configured(self) -> bool:
        key = self.openai_api_key if self.mock_exam_provider == "openai" else self.gemini_api_key
        return key is not None and bool(key.get_secret_value())

    @property
    def mock_exam_analysis_active(self) -> bool:
        """학생 비교 분석을 요청할 수 있음: 플래그 + 배포 환경이면 약관 확인.
        배포 환경에서는 Gemini를
        쓰지 않는다 (18세 미만 이용 서비스 금지 약관). 키는 Worker에서만 쓴다."""
        if self.is_deployed and self.mock_exam_provider == "gemini":
            return False
        return self.mock_exam_analysis_enabled and not self.ai_terms_blocked

    @property
    def teen_ai_allowed(self) -> bool:
        """만 14~17세 외부 AI: 운영자 허용 + 보호자 본인 확인 방식 확인 (v1.6.2)."""
        return self.ai_teens_enabled and self.ai_teen_guardian_identity_verified

    @property
    def gemini_provider_blocked(self) -> bool:
        """v1.6: 배포 환경에서는 요약·성장 AI에 Gemini를 쓰지 않는다. Gemini API 약관(Age
        Requirements)과 Google Cloud Service Specific Terms §20(d)는 18세 미만이 이용할 가능성이
        높은 서비스를 금지한다 (docs/ai-provider-minors-v1.6.md)."""
        return self.is_deployed and self.ai_provider == "gemini"

    @property
    def ai_summary_active(self) -> bool:
        """AI 첨삭 요약을 실제로 쓸 수 있음 (플래그 + 배포 환경에서는 운영자 확인)."""
        return (
            self.ai_summary_enabled
            and not self.ai_terms_blocked
            and not self.gemini_provider_blocked
        )

    @property
    def growth_ai_active(self) -> bool:
        return (
            self.growth_ai_enabled
            and not self.ai_terms_blocked
            and not self.gemini_provider_blocked
        )

    @property
    def image_edit_active(self) -> bool:
        """AI 수정본 생성 요청을 받을 수 있음 (v1.3). 배포 환경은 운영자 확인 두 가지 필요."""
        if not self.image_edit_enabled:
            return False
        if self.is_deployed:
            return self.ai_provider_terms_confirmed and self.image_edit_operator_confirmed
        return True

    @property
    def image_edit_configured(self) -> bool:
        """Worker에 OpenAI 키가 있음 (이미지 수정은 OpenAI만 사용, 요약 제공자 설정과 무관)."""
        key = self.openai_api_key
        return key is not None and bool(key.get_secret_value())

    @property
    def image_edit_zdr_compatible(self) -> bool:
        return self.image_edit_model in self.image_edit_zdr_models

    @property
    def llm_configured(self) -> bool:
        """선택한 제공자의 API 키가 있음 (Worker)."""
        key = self.openai_api_key if self.ai_provider == "openai" else self.gemini_api_key
        return key is not None and bool(key.get_secret_value())

    @property
    def gemini_configured(self) -> bool:
        return self.gemini_api_key is not None and bool(self.gemini_api_key.get_secret_value())

    @property
    def database_configured(self) -> bool:
        return self.database_url is not None

    @property
    def disable_prepared_statements(self) -> bool:
        if self.db_disable_prepared_statements is not None:
            return self.db_disable_prepared_statements
        if self.database_url is None:
            return False
        port = make_url(self.database_url.get_secret_value()).port
        return port == SUPABASE_TRANSACTION_POOLER_PORT


def _format_validation_error(exc: ValidationError) -> str:
    lines = []
    for error in exc.errors(include_input=False, include_url=False):
        field = ".".join(str(part) for part in error["loc"]).upper() or "SETTINGS"
        message = error["msg"].removeprefix("Value error, ")
        lines.append(f"  - {field}: {message}")
    return (
        "환경변수 설정이 올바르지 않습니다:\n"
        + "\n".join(lines)
        + "\n.env.example을 참고해 backend/.env 또는 환경변수를 확인하세요."
    )


def load_settings(**overrides: object) -> Settings:
    """Settings를 생성하고, 실패 시 비밀값이 없는 읽기 쉬운 ConfigurationError를 던진다.

    `ENV_FILE` 환경변수로 읽을 .env 파일 경로를 바꿀 수 있다 (빈 값이면 .env 파일을 읽지 않음).
    """
    env_file = os.environ.get("ENV_FILE", ".env") or None
    try:
        return Settings(_env_file=env_file, **overrides)  # type: ignore[call-arg]
    except ValidationError as exc:
        # `from None`: pydantic 원본 예외에는 입력값(비밀번호 등)이 포함될 수 있다.
        raise ConfigurationError(_format_validation_error(exc)) from None


@lru_cache
def get_settings() -> Settings:
    return load_settings()

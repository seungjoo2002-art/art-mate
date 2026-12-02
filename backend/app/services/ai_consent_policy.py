"""외부 AI 전송 동의의 유효성 판정 (v0.9.6). API와 Worker가 같은 규칙을 쓴다.

근거 (2026-11 확인, 법률 검토 전)
- OpenAI Under-18 API guidance: 미성년자(18세 미만)에게 안전하고 연령에 맞는 콘텐츠, 연령에 맞는
  AI 안내, 필터·모니터링, 필요 시 연령 확인, 최신 주력 모델. "13세 미만 또는 해당 지역의 디지털 동의
  연령 미만" 아동의 개인정보는 ZDR을 먼저 적용하기 전에는 처리하지 않는다. (보호자 동의 언급 없음)
- 개인정보 보호법 제22조의2: 만 14세 미만은 법정대리인 동의 + 동의 확인(시행령 제17조의2).
  만 14세 이상은 본인 동의 가능. → 한국의 "디지털 동의 연령"을 만 14세로 보고 만 14세 미만을 ZDR
  대상으로 본다 (보수적 해석 — 법률 검토로 확정).
- 국외 이전(제28조의8): AI 전송 동의서에서 별도 동의로 받는다.

판정 순서 (모두 만족해야 유효)
1. 철회되지 않음, 현재 동의서 버전, 현재 제공자(AI_PROVIDER), 연령 구간 기록
2. ADULT: 유효
3. TEEN(만 14~17세): AI_TEENS_ENABLED가 켜져 있어야 함. AI_TEEN_GUARDIAN_REQUIRED면 보호자 확인도
4. UNDER_14: AI_UNDER14_ENABLED와 AI_ZDR_APPROVED가 모두 켜져 있고 법정대리인 확인이 있어야 함
학년(profiles.grade)은 판정에 쓰지 않는다 (중학생이어도 나이는 다를 수 있음).
"""

from __future__ import annotations

import calendar
import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.core.config import Settings
from app.models.ai_feedback import AiProcessingConsent
from app.models.enums import AiAgeBand, AiConsentPurpose, AiProvider

GUARDIAN_LINK_DAYS = 7
_BIRTH = re.compile(r"^(19|20)\d{2}-(0[1-9]|1[0-2])$")

# 화면·API에서 쓰는 사유 코드
NOT_CONSENTED = "NOT_CONSENTED"  # 동의 없음·철회·이전 버전·다른 제공자
GUARDIAN_PENDING = "GUARDIAN_PENDING"  # 보호자 확인 대기
TEEN_NOT_ENABLED = "TEEN_NOT_ENABLED"  # 만 14~17세 전송을 운영자가 아직 허용하지 않음
UNDER_14_BLOCKED = "UNDER_14_BLOCKED"  # 만 14세 미만 (법정대리인 확인 방법·ZDR 승인 전)
# v1.5 실기 모의고사 합격작 비교(Gemini): Gemini API 추가 약관상 만 18세 미만 사용 불가 (운영자 허용
# 전)
PROVIDER_AGE_RESTRICTED = "PROVIDER_AGE_RESTRICTED"


def provider_for(settings: Settings, purpose: AiConsentPurpose | None = None) -> AiProvider:
    """목적별 외부 AI 제공자. v1.3 작품 이미지(VISUAL_CRITIQUE)는 OpenAI만 쓴다 (Gemini API 약관은
    18세 미만이 이용할 가능성이 높은 서비스를 금지 → 이미지 수정에 쓰지 않음)."""
    if purpose == AiConsentPurpose.VISUAL_CRITIQUE:
        return AiProvider.OPENAI
    # v1.6 실기 모의고사 합격작 비교: 합격작 분석과 같은 공급자 (운영 기본 OpenAI)
    if purpose == AiConsentPurpose.MOCK_EXAM_COMPARISON:
        if settings.mock_exam_provider == "gemini":
            return AiProvider.GOOGLE_GEMINI
        return AiProvider.OPENAI
    return AiProvider.OPENAI if settings.ai_provider == "openai" else AiProvider.GOOGLE_GEMINI


def required_version(settings: Settings, purpose: AiConsentPurpose) -> str:
    if purpose == AiConsentPurpose.GROWTH_COACHING:
        return settings.ai_growth_consent_version
    if purpose == AiConsentPurpose.VISUAL_CRITIQUE:
        return settings.ai_visual_consent_version
    if purpose == AiConsentPurpose.MOCK_EXAM_COMPARISON:
        return settings.ai_mock_exam_consent_version
    return settings.ai_consent_version


def parse_birth_year_month(value: str) -> tuple[int, int]:
    if not _BIRTH.match(value):
        raise ValueError("birth_year_month must be YYYY-MM")
    year, month = (int(part) for part in value.split("-"))
    return year, month


# v1.6.3 민법상 성년 (만 19세). 그 전까지 외부 AI는 미성년자 정책을 따른다
ADULT_AGE = 19


def age_band(birth_year_month: str, today: date) -> AiAgeBand:
    """생년월 → 연령 구간. 생일을 그 달 마지막 날로 보아 나이를 적게(보수적으로) 계산한다.

    v1.6.3: 민법 제4조(만 19세 성년)에 맞춰 만 14~18세를 TEEN(미성년자)으로 본다.
    미래 날짜는 ValueError.
    """
    year, month = parse_birth_year_month(birth_year_month)
    birthday = date(year, month, calendar.monthrange(year, month)[1])
    if birthday > today:
        raise ValueError("birth date is in the future")
    age = today.year - birthday.year - ((today.month, today.day) < (birthday.month, birthday.day))
    if age < 14:
        return AiAgeBand.UNDER_14
    if age < ADULT_AGE:
        return AiAgeBand.TEEN
    return AiAgeBand.ADULT


def needs_guardian(
    band: AiAgeBand | None, settings: Settings, purpose: AiConsentPurpose | None = None
) -> bool:
    """이 연령 구간에 보호자(법정대리인) 확인이 필요한지.

    v1.3 작품 이미지(VISUAL_CRITIQUE): OpenAI Services Agreement §3.3(c)는 미성년자(18세 미만)가
    보호자 동의 없이 서비스를 쓰지 않게 하라고 정한다 → 만 14~17세도 설정과 무관하게 보호자 확인.
    """
    if band == AiAgeBand.UNDER_14:
        return True
    # 작품 이미지를 OpenAI로 보내는 기능(AI 수정본·합격작 비교): 만 14~17세도 보호자 확인
    if band == AiAgeBand.TEEN and purpose in (
        AiConsentPurpose.VISUAL_CRITIQUE,
        AiConsentPurpose.MOCK_EXAM_COMPARISON,
    ):
        return True
    return band == AiAgeBand.TEEN and settings.ai_teen_guardian_required


@dataclass(frozen=True)
class ConsentState:
    is_valid: bool
    reason: str | None  # NOT_CONSENTED / TEEN_NOT_ENABLED / UNDER_14_BLOCKED / GUARDIAN_PENDING


def evaluate(
    consent: AiProcessingConsent | None, settings: Settings, purpose: AiConsentPurpose
) -> ConsentState:
    if (
        consent is None
        or consent.revoked_at is not None
        or consent.policy_version != required_version(settings, purpose)
        or consent.provider != provider_for(settings, purpose)
        or consent.age_band is None
    ):
        return ConsentState(False, NOT_CONSENTED)
    band = consent.age_band
    # v1.5 Gemini 약관: 만 18세 미만은 운영자가 법률 검토 후 허용하기 전까지 보내지 않는다
    if (
        purpose == AiConsentPurpose.MOCK_EXAM_COMPARISON
        and settings.mock_exam_provider == "gemini"
        and band != AiAgeBand.ADULT
        and not settings.mock_exam_gemini_minors_allowed
    ):
        return ConsentState(False, PROVIDER_AGE_RESTRICTED)
    if band == AiAgeBand.TEEN and not settings.teen_ai_allowed:
        return ConsentState(False, TEEN_NOT_ENABLED)
    if band == AiAgeBand.UNDER_14 and not (
        settings.ai_under14_enabled and settings.ai_zdr_approved
    ):
        return ConsentState(False, UNDER_14_BLOCKED)
    # v1.3 작품 이미지: 모델이 ZDR 호환 목록에 있어야 함 (ZDR '호환'과 조직의 ZDR '승인'은 별개 —
    # 승인 여부는 위의 AI_ZDR_APPROVED가 나타낸다)
    if (
        band == AiAgeBand.UNDER_14
        and purpose == AiConsentPurpose.VISUAL_CRITIQUE
        and not settings.image_edit_zdr_compatible
    ):
        return ConsentState(False, UNDER_14_BLOCKED)
    if needs_guardian(band, settings, purpose) and consent.guardian_confirmed_at is None:
        return ConsentState(False, GUARDIAN_PENDING)
    return ConsentState(True, None)


def new_guardian_token(now: datetime) -> tuple[str, str, datetime]:
    """(원문 토큰, SHA-256, 만료 시각). 원문은 응답으로 한 번만 돌려주고 저장하지 않는다."""
    token = secrets.token_urlsafe(32)
    return token, hash_token(token), now + timedelta(days=GUARDIAN_LINK_DAYS)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

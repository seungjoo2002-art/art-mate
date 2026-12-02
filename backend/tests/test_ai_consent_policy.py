"""AI 전송 동의 판정 (v0.9.6): 만 14세 기준 연령 구간, 연령별 운영자 허용, 보호자 확인, ZDR."""

import datetime as dt
import uuid
from datetime import date

import pytest

from app.models.ai_feedback import AiProcessingConsent
from app.models.enums import AiAgeBand, AiConsentPurpose, AiProvider, ConsentGrantor
from app.services import ai_consent_policy as policy
from tests.conftest import make_settings

TODAY = date(2026, 11, 13)
PURPOSE = AiConsentPurpose.FEEDBACK_SUMMARY
NOW = dt.datetime(2026, 11, 13, tzinfo=dt.UTC)


@pytest.mark.parametrize(
    ("birth", "band"),
    [
        # 만 14세 경계 (생일은 그 달 말일로 가정 → 나이를 적게 계산)
        ("2012-11", AiAgeBand.UNDER_14),  # 11월 말 생일 → 오늘(11-13)은 아직 13세
        ("2012-10", AiAgeBand.TEEN),  # 10월 말 생일 지남 → 14세
        ("2012-12", AiAgeBand.UNDER_14),
        ("2013-01", AiAgeBand.UNDER_14),
        ("2016-05", AiAgeBand.UNDER_14),  # 10세
        # v1.6.3 민법상 성년 만 19세 경계 (만 18세는 미성년자 = TEEN)
        ("2008-11", AiAgeBand.TEEN),  # 아직 17세
        ("2008-10", AiAgeBand.TEEN),  # 18세 → 미성년자
        ("2007-11", AiAgeBand.TEEN),  # 11월 말 생일 → 아직 18세
        ("2007-10", AiAgeBand.ADULT),  # 19세
        ("1990-05", AiAgeBand.ADULT),
    ],
)
def test_age_band_korean_14_and_19_boundaries(birth: str, band: AiAgeBand) -> None:
    assert policy.age_band(birth, TODAY) == band


def test_age_band_exact_birthday_month_end() -> None:
    # 2012-11 생 → 2026-11-30에 만 14세가 된다고 본다
    assert policy.age_band("2012-11", date(2026, 11, 29)) == AiAgeBand.UNDER_14
    assert policy.age_band("2012-11", date(2026, 11, 30)) == AiAgeBand.TEEN


@pytest.mark.parametrize("birth", ["2027-01", "2026-13", "26-01", "1890-01", "2009/03"])
def test_age_band_rejects_invalid(birth: str) -> None:
    with pytest.raises(ValueError):
        policy.age_band(birth, TODAY)


def _consent(**overrides) -> AiProcessingConsent:  # type: ignore[no-untyped-def]
    values = {
        "id": uuid.uuid4(),
        "user_id": uuid.uuid4(),
        "provider": AiProvider.OPENAI,
        "purpose": PURPOSE,
        "policy_version": "2026-12-ai-v3",
        "granted_by": ConsentGrantor.SELF,
        "granted_at": NOW,
        "revoked_at": None,
        "age_band": AiAgeBand.ADULT,
        "guardian_confirmed_at": None,
    }
    return AiProcessingConsent(**(values | overrides))


def _state(consent, **settings):  # type: ignore[no-untyped-def]
    result = policy.evaluate(consent, make_settings(**settings), PURPOSE)
    return (result.is_valid, result.reason)


def test_common_rules() -> None:
    assert _state(_consent()) == (True, None)
    assert _state(None) == (False, "NOT_CONSENTED")
    assert _state(_consent(revoked_at=NOW)) == (False, "NOT_CONSENTED")
    assert _state(_consent(policy_version="2026-11-ai-v1")) == (False, "NOT_CONSENTED")
    # 이전 제공자(Gemini) 동의로는 OpenAI 전송 불가
    assert _state(_consent(provider=AiProvider.GOOGLE_GEMINI)) == (False, "NOT_CONSENTED")
    assert _state(_consent(age_band=None)) == (False, "NOT_CONSENTED")  # 연령 확인 없는 이전 동의


def test_teen_self_consent_only_after_operator_enables() -> None:
    teen = _consent(age_band=AiAgeBand.TEEN)
    assert _state(teen) == (False, "TEEN_NOT_ENABLED")  # 배포 기본값: 차단
    assert _state(teen, ai_teens_enabled=True, ai_teen_guardian_identity_verified=True) == (
        True,
        None,
    )  # 국내법: 본인 동의
    # 보호자 허락이 필요하다고 판단되면 운영자가 켬
    required = {
        "ai_teens_enabled": True,
        "ai_teen_guardian_identity_verified": True,
        "ai_teen_guardian_required": True,
    }
    assert _state(teen, **required) == (False, "GUARDIAN_PENDING")
    assert _state(_consent(age_band=AiAgeBand.TEEN, guardian_confirmed_at=NOW), **required) == (
        True,
        None,
    )
    # 운영자가 끄면 즉시 다시 차단 (보호자 확인과 무관)
    confirmed = _consent(age_band=AiAgeBand.TEEN, guardian_confirmed_at=NOW)
    assert _state(confirmed) == (False, "TEEN_NOT_ENABLED")


def test_under_14_needs_operator_zdr_and_guardian() -> None:
    child = _consent(age_band=AiAgeBand.UNDER_14)
    confirmed = _consent(age_band=AiAgeBand.UNDER_14, guardian_confirmed_at=NOW)
    for settings in (
        {},
        {"ai_under14_enabled": True},  # ZDR 없음
        {"ai_zdr_approved": True},  # 운영자 허용 없음
        {
            "ai_teens_enabled": True,
            "ai_teen_guardian_identity_verified": True,
            "ai_zdr_approved": True,
        },  # 청소년 허용은 무관
    ):
        assert _state(confirmed, **settings) == (False, "UNDER_14_BLOCKED")
    both = {"ai_under14_enabled": True, "ai_zdr_approved": True}
    assert _state(child, **both) == (False, "GUARDIAN_PENDING")  # 법정대리인 확인 필수
    assert _state(confirmed, **both) == (True, None)


def test_needs_guardian() -> None:
    assert policy.needs_guardian(AiAgeBand.UNDER_14, make_settings())
    assert not policy.needs_guardian(AiAgeBand.TEEN, make_settings())
    assert policy.needs_guardian(AiAgeBand.TEEN, make_settings(ai_teen_guardian_required=True))
    assert not policy.needs_guardian(AiAgeBand.ADULT, make_settings(ai_teen_guardian_required=True))


def test_guardian_token_is_hashed_and_expires() -> None:
    token, digest, expires = policy.new_guardian_token(NOW)
    assert len(token) >= 40 and digest == policy.hash_token(token) and digest != token
    assert expires - NOW == dt.timedelta(days=policy.GUARDIAN_LINK_DAYS)


# ------------------------------------------------------------------ v1.6 실기 모의고사 공급자·연령

MOCK = AiConsentPurpose.MOCK_EXAM_COMPARISON


def _mock_state(consent, **settings):  # type: ignore[no-untyped-def]
    s = make_settings(**settings)
    consent.policy_version = s.ai_mock_exam_consent_version
    consent.purpose = MOCK
    result = policy.evaluate(consent, s, MOCK)
    return (result.is_valid, result.reason)


def test_mock_exam_defaults_to_openai_and_teen_needs_guardian() -> None:
    """OpenAI §3.3(c): 미성년자는 보호자 동의 조건 → 만 14~17세는 설정과 무관하게 보호자 확인."""
    assert policy.provider_for(make_settings(), MOCK) == AiProvider.OPENAI
    teen = _consent(age_band=AiAgeBand.TEEN)
    assert _mock_state(teen, ai_teens_enabled=False) == (False, "TEEN_NOT_ENABLED")
    assert _mock_state(
        teen,
        ai_teens_enabled=True,
        ai_teen_guardian_identity_verified=True,
        ai_teen_guardian_required=False,
    ) == (
        False,
        "GUARDIAN_PENDING",
    )
    confirmed = _consent(age_band=AiAgeBand.TEEN, guardian_confirmed_at=NOW)
    assert _mock_state(
        confirmed, ai_teens_enabled=True, ai_teen_guardian_identity_verified=True
    ) == (True, None)
    # 만 14세 미만은 보호자 확인이 있어도 ZDR 승인 전까지 차단
    child = _consent(age_band=AiAgeBand.UNDER_14, guardian_confirmed_at=NOW)
    assert _mock_state(
        child,
        ai_teens_enabled=True,
        ai_teen_guardian_identity_verified=True,
        ai_under14_enabled=True,
    ) == (
        False,
        "UNDER_14_BLOCKED",
    )


def test_mock_exam_gemini_blocks_all_minors_even_with_guardian() -> None:
    """Gemini API·Vertex AI 약관: 18세 미만 이용 서비스 금지 → 보호자 동의로 우회하지 않는다."""
    s = {
        "mock_exam_provider": "gemini",
        "ai_teens_enabled": True,
        "ai_teen_guardian_identity_verified": True,
    }
    assert policy.provider_for(make_settings(**s), MOCK) == AiProvider.GOOGLE_GEMINI
    teen = _consent(
        age_band=AiAgeBand.TEEN, provider=AiProvider.GOOGLE_GEMINI, guardian_confirmed_at=NOW
    )
    assert _mock_state(teen, **s) == (False, "PROVIDER_AGE_RESTRICTED")
    adult = _consent(age_band=AiAgeBand.ADULT, provider=AiProvider.GOOGLE_GEMINI)
    assert _mock_state(adult, **s) == (True, None)


def test_mock_exam_gemini_never_active_when_deployed() -> None:
    # 운영 설정 검증(필수 값)은 건너뛰고 환경만 운영으로 바꾼다
    s = make_settings(
        mock_exam_provider="gemini",
        mock_exam_analysis_enabled=True,
        ai_provider_terms_confirmed=True,
        gemini_api_key="k",
    ).model_copy(update={"app_env": "production"})
    assert s.mock_exam_analysis_active is False
    from app.mock_exam_analysis.openai_vision import build_vision

    with pytest.raises(ValueError):
        build_vision(s)


def test_summary_and_growth_never_use_gemini_when_deployed() -> None:
    """v1.6: 배포 환경에서 AI_PROVIDER=gemini로 잘못 설정해도 요약·성장 AI는 꺼진다."""
    base = {
        "ai_summary_enabled": True,
        "growth_ai_enabled": True,
        "ai_provider_terms_confirmed": True,
        "gemini_api_key": "k",
        "openai_api_key": "k",
    }
    gemini = make_settings(ai_provider="gemini", **base).model_copy(
        update={"app_env": "production"}
    )
    assert gemini.ai_summary_active is False and gemini.growth_ai_active is False
    openai = make_settings(ai_provider="openai", **base).model_copy(
        update={"app_env": "production"}
    )
    assert openai.ai_summary_active is True and openai.growth_ai_active is True
    # 개발 환경에서는 Gemini 비교 실험 가능 (성인 개발 데이터만)
    dev = make_settings(ai_provider="gemini", **base)
    assert dev.ai_summary_active is True


def test_teen_ai_needs_verified_guardian_identity_method() -> None:
    """v1.6.2: AI_TEENS_ENABLED만으로는 열리지 않는다. 보호자 본인 확인 방식이 확인돼야 한다.
    보호자 링크 확인(본인인증 아님)이 끝난 동의도 막힌다. 만 14세 미만·성인 판정은 그대로."""
    confirmed = _consent(age_band=AiAgeBand.TEEN, guardian_confirmed_at=NOW)
    on = {"ai_teens_enabled": True, "ai_teen_guardian_required": True}
    assert _state(confirmed, **on) == (False, "TEEN_NOT_ENABLED")
    fresh = _consent(age_band=AiAgeBand.TEEN, guardian_confirmed_at=NOW)
    assert _mock_state(fresh, **on) == (False, "TEEN_NOT_ENABLED")
    confirmed = _consent(age_band=AiAgeBand.TEEN, guardian_confirmed_at=NOW)
    assert _state(confirmed, **on, ai_teen_guardian_identity_verified=True) == (True, None)
    assert make_settings(**on).teen_ai_allowed is False
    adult = _consent(age_band=AiAgeBand.ADULT)
    assert _state(adult, **on) == (True, None)
    child = _consent(age_band=AiAgeBand.UNDER_14, guardian_confirmed_at=NOW)
    assert _state(child, **on, ai_teen_guardian_identity_verified=True)[1] == "UNDER_14_BLOCKED"

"""v1.5 mock exam analysis: department-first selection, provenance, AI analysis, cost log

기존 표 (열·허용값 추가만, 기존 행의 값은 바꾸지 않음 — 새 열은 기본값)
- departments.sort_order: 학과를 독립 선택지로 보여 줄 순서
- exam_unit_departments.mapping_status/mapping_note: 학과↔실기 단위 연결 근거 (공식/제공 자료/시연용)
- practical_exams.source_campus/data_purpose/student_notice: 실제 자료 출처 캠퍼스·사용 목적·화면 안내
- trend_summaries.data_status/basis_note: 실제 분석 경향과 시연용 예시 구분
- accepted_works: 출처 대학·캠퍼스·캡션·원본 파일명·유사 이미지 해시·이용 권한·분석 상태/버전/오류
- accepted_work_features: observation(관찰/미관찰/불확실)·region·related_metrics
- mock_exam_attempts.department_id/department_name: 학생이 고른 학과
- mock_exam_internal_analyses.photo_sha256/error_code, mock_exam_feedbacks.photo_id/improvement_keys/model
- ai_processing_jobs.job_type += MOCK_EXAM_ANALYZE (+ 대상·중복 방지 CHECK)
- ai_processing_consents.purpose += MOCK_EXAM_COMPARISON

새 표 (RLS 활성화, 정책 없음 → 백엔드만)
- mock_exam_ai_calls: 외부 AI 호출 1건당 모델·토큰·응답 시간·추정 비용 (본문 저장 안 함)

downgrade: 새 표·열 삭제, 허용값 원복 (MOCK_EXAM_* 작업·동의 행이 있으면 먼저 지운다).

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-02 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0019"
down_revision: str | Sequence[str] | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JOB_TYPES_V13 = "('TRANSCRIBE', 'SUMMARIZE', 'GROWTH_REPORT', 'PRACTICE_RECOMMEND', 'IMAGE_REVISE')"
JOB_TYPES_V15 = (
    "('TRANSCRIBE', 'SUMMARIZE', 'GROWTH_REPORT', 'PRACTICE_RECOMMEND', 'IMAGE_REVISE',"
    " 'MOCK_EXAM_ANALYZE')"
)
PURPOSES_V13 = "('FEEDBACK_SUMMARY', 'GROWTH_COACHING', 'VISUAL_CRITIQUE')"
PURPOSES_V15 = "('FEEDBACK_SUMMARY', 'GROWTH_COACHING', 'VISUAL_CRITIQUE', 'MOCK_EXAM_COMPARISON')"
AI_PURPOSES = (
    "('ACCEPTED_FEATURES', 'EXAM_DISCOVERY', 'TREND_SUMMARY', 'STUDENT_FEATURES',"
    " 'STUDENT_FEEDBACK', 'MODEL_COMPARISON', 'MODEL_LIST')"
)
NEW_TABLES = ("mock_exam_ai_calls",)


def _replace_check(table: str, name: str, condition: str) -> None:
    op.drop_constraint(op.f(f"ck_{table}_{name}"), table, type_="check")
    op.create_check_constraint(name, table, condition)


def _add_enum(table: str, name: str, values: str, default: str) -> None:
    """varchar(20) + CHECK (app.db.base.enum_column과 같은 저장 방식)."""
    op.add_column(
        table, sa.Column(name, sa.String(length=20), server_default=default, nullable=False)
    )
    op.create_check_constraint(name, table, f"{name} IN {values}")


def upgrade() -> None:
    op.add_column(
        "departments",
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("100"), nullable=False),
    )
    _add_enum(
        "exam_unit_departments", "mapping_status", "('OFFICIAL', 'SOURCE_DATA', 'DEMO')", "OFFICIAL"
    )
    op.add_column(
        "exam_unit_departments", sa.Column("mapping_note", sa.String(length=300), nullable=True)
    )

    op.add_column("practical_exams", sa.Column("source_campus", sa.String(50), nullable=True))
    _add_enum("practical_exams", "data_purpose", "('SERVICE', 'DEMO_SHOWCASE')", "SERVICE")
    op.add_column("practical_exams", sa.Column("student_notice", sa.String(300), nullable=True))

    _add_enum("trend_summaries", "data_status", "('VERIFIED', 'UNVERIFIED', 'DEMO')", "UNVERIFIED")
    op.add_column("trend_summaries", sa.Column("basis_note", sa.String(200), nullable=True))

    for name, column_type in (
        ("source_university", sa.String(100)),
        ("source_campus", sa.String(50)),
        ("source_caption", sa.String(300)),
        ("original_filename", sa.String(255)),
        ("perceptual_hash", sa.String(32)),
        ("rights_checked_at", sa.DateTime(timezone=True)),
        ("exclusion_reason", sa.String(300)),
        ("analysis_version", sa.String(40)),
        ("analysis_error", sa.String(300)),
    ):
        op.add_column("accepted_works", sa.Column(name, column_type, nullable=True))
    # 무료 등급 Gemini(입력이 Google 제품 개선에 쓰일 수 있음)로 보내도 되는 작품인지 (운영자 확인)
    op.add_column(
        "accepted_works",
        sa.Column("free_tier_allowed", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    _add_enum("accepted_works", "rights_status", "('CONFIRMED', 'UNCONFIRMED')", "UNCONFIRMED")
    _add_enum(
        "accepted_works",
        "analysis_status",
        "('PENDING', 'SUCCEEDED', 'FAILED', 'UNRELIABLE')",
        "PENDING",
    )

    _add_enum(
        "accepted_work_features",
        "observation",
        "('OBSERVED', 'NOT_OBSERVED', 'UNCERTAIN')",
        "OBSERVED",
    )
    op.add_column("accepted_work_features", sa.Column("region", sa.String(200), nullable=True))
    op.add_column(
        "accepted_work_features",
        sa.Column("related_metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    op.add_column("mock_exam_attempts", sa.Column("department_id", sa.Uuid(), nullable=True))
    op.add_column("mock_exam_attempts", sa.Column("department_name", sa.String(100), nullable=True))
    op.create_foreign_key(
        op.f("fk_mock_exam_attempts_department_id_departments"),
        "mock_exam_attempts",
        "departments",
        ["department_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column(
        "mock_exam_internal_analyses", sa.Column("photo_sha256", sa.String(64), nullable=True)
    )
    op.add_column(
        "mock_exam_internal_analyses", sa.Column("error_code", sa.String(50), nullable=True)
    )
    op.add_column("mock_exam_feedbacks", sa.Column("photo_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_mock_exam_feedbacks_photo_id_artwork_photos"),
        "mock_exam_feedbacks",
        "artwork_photos",
        ["photo_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "mock_exam_feedbacks",
        sa.Column(
            "improvement_keys",
            postgresql.ARRAY(sa.String(80)),
            server_default=sa.text("'{}'::varchar[]"),
            nullable=False,
        ),
    )
    op.add_column("mock_exam_feedbacks", sa.Column("model", sa.String(80), nullable=True))

    op.create_table(
        "mock_exam_ai_calls",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "purpose",
            sa.String(length=20),
            sa.CheckConstraint(f"purpose IN {AI_PURPOSES}", name="purpose"),
            nullable=False,
        ),
        sa.Column("model", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("error_code", sa.String(length=50), nullable=True),
        sa.Column("input_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("output_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("latency_ms", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "estimated_cost_usd",
            sa.Numeric(precision=12, scale=6),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("exam_id", sa.Uuid(), nullable=True),
        sa.Column("accepted_work_id", sa.Uuid(), nullable=True),
        sa.Column("attempt_id", sa.Uuid(), nullable=True),
        sa.Column("label", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["exam_id"],
            ["practical_exams.id"],
            name=op.f("fk_mock_exam_ai_calls_exam_id_practical_exams"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["accepted_work_id"],
            ["accepted_works.id"],
            name=op.f("fk_mock_exam_ai_calls_accepted_work_id_accepted_works"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["mock_exam_attempts.id"],
            name=op.f("fk_mock_exam_ai_calls_attempt_id_mock_exam_attempts"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mock_exam_ai_calls")),
    )
    op.create_index(
        "ix_mock_exam_ai_calls_purpose", "mock_exam_ai_calls", ["purpose", "created_at"]
    )
    op.create_index("ix_mock_exam_ai_calls_attempt", "mock_exam_ai_calls", ["attempt_id"])
    for table in NEW_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")

    _replace_check("ai_processing_jobs", "job_type", f"job_type IN {JOB_TYPES_V15}")
    op.create_check_constraint(
        "mock_exam_job_has_target",
        "ai_processing_jobs",
        "job_type <> 'MOCK_EXAM_ANALYZE' OR (artwork_id IS NOT NULL AND dedupe_key IS NOT NULL)",
    )
    _replace_check("ai_processing_consents", "purpose", f"purpose IN {PURPOSES_V15}")


def downgrade() -> None:
    op.execute("DELETE FROM ai_processing_consents WHERE purpose = 'MOCK_EXAM_COMPARISON'")
    _replace_check("ai_processing_consents", "purpose", f"purpose IN {PURPOSES_V13}")
    op.execute("DELETE FROM ai_processing_jobs WHERE job_type = 'MOCK_EXAM_ANALYZE'")
    op.drop_constraint(
        op.f("ck_ai_processing_jobs_mock_exam_job_has_target"), "ai_processing_jobs", type_="check"
    )
    _replace_check("ai_processing_jobs", "job_type", f"job_type IN {JOB_TYPES_V13}")

    op.drop_index("ix_mock_exam_ai_calls_attempt", table_name="mock_exam_ai_calls")
    op.drop_index("ix_mock_exam_ai_calls_purpose", table_name="mock_exam_ai_calls")
    op.drop_table("mock_exam_ai_calls")

    op.drop_column("mock_exam_feedbacks", "model")
    op.drop_column("mock_exam_feedbacks", "improvement_keys")
    op.drop_constraint(
        op.f("fk_mock_exam_feedbacks_photo_id_artwork_photos"),
        "mock_exam_feedbacks",
        type_="foreignkey",
    )
    op.drop_column("mock_exam_feedbacks", "photo_id")
    op.drop_column("mock_exam_internal_analyses", "error_code")
    op.drop_column("mock_exam_internal_analyses", "photo_sha256")
    op.drop_constraint(
        op.f("fk_mock_exam_attempts_department_id_departments"),
        "mock_exam_attempts",
        type_="foreignkey",
    )
    op.drop_column("mock_exam_attempts", "department_name")
    op.drop_column("mock_exam_attempts", "department_id")
    for name in ("related_metrics", "region", "observation"):
        op.drop_column("accepted_work_features", name)
    for name in (
        "free_tier_allowed",
        "analysis_status",
        "rights_status",
        "analysis_error",
        "analysis_version",
        "exclusion_reason",
        "rights_checked_at",
        "perceptual_hash",
        "original_filename",
        "source_caption",
        "source_campus",
        "source_university",
    ):
        op.drop_column("accepted_works", name)
    op.drop_column("trend_summaries", "basis_note")
    op.drop_column("trend_summaries", "data_status")
    op.drop_column("practical_exams", "student_notice")
    op.drop_column("practical_exams", "data_purpose")
    op.drop_column("practical_exams", "source_campus")
    op.drop_column("exam_unit_departments", "mapping_note")
    op.drop_column("exam_unit_departments", "mapping_status")
    op.drop_column("departments", "sort_order")

"""v1.6.3 minor AI consent record, locked AI age, AI revision cost basis

- profiles.ai_birth_year_month: AI 이용 연령 확인용 생년월 (처음 동의 때 저장, 학생이 바꿀 수 없음)
- ai_processing_consents.minor_attested_at: 만 14~18세 학생 본인의 '보호자 동의를 받았다' 체크 시각
- artwork_ai_revisions.cost_basis: 비용 근거 NONE / TOKENS(응답 토큰) / ESTIMATED(1회 추정)
  기존 행은 기록에서 유추해 채운다 (토큰이 있으면 TOKENS, 토큰 없이 비용만 있으면 ESTIMATED)

열 추가만 (이전 코드와 호환). 기존 사용자·작품 데이터는 바꾸지 않는다.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-03 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0023"
down_revision: str | Sequence[str] | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("profiles", sa.Column("ai_birth_year_month", sa.String(length=7), nullable=True))
    op.add_column(
        "ai_processing_consents",
        sa.Column("minor_attested_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "artwork_ai_revisions",
        sa.Column(
            "cost_basis",
            sa.String(length=20),
            server_default=sa.text("'NONE'"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "cost_basis",
        "artwork_ai_revisions",
        "cost_basis IN ('NONE', 'TOKENS', 'ESTIMATED')",
    )
    op.execute(
        "UPDATE artwork_ai_revisions SET cost_basis = CASE"
        " WHEN output_tokens > 0 OR input_tokens > 0 THEN 'TOKENS'"
        " WHEN estimated_cost_usd > 0 THEN 'ESTIMATED' ELSE 'NONE' END"
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_artwork_ai_revisions_cost_basis"), "artwork_ai_revisions", type_="check"
    )
    op.drop_column("artwork_ai_revisions", "cost_basis")
    op.drop_column("ai_processing_consents", "minor_attested_at")
    op.drop_column("profiles", "ai_birth_year_month")

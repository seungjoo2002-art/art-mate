"""v1.6 mock exam: comparison-ready notification

- notifications.type += MOCK_EXAM_READY (합격작 비교 분석 완료 — 다른 화면으로 가도 알림으로 확인)
- notifications.mock_exam_attempt_id: 결과 화면 링크 (응시를 지우면 알림도 함께, CASCADE)

기존 행은 바꾸지 않는다 (열 추가·허용값 추가만, 이전 코드와 호환).
downgrade: 새 유형 알림을 지우고 열·허용값 원복.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-02 18:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0020"
down_revision: str | Sequence[str] | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOTIFICATION_TYPES_V13 = (
    "('REPORT_READY', 'TASK_RECOMMENDED', 'TASK_REMINDER', 'GOAL_CHECK', 'AI_REVISION_READY')"
)
NOTIFICATION_TYPES_V16 = (
    "('REPORT_READY', 'TASK_RECOMMENDED', 'TASK_REMINDER', 'GOAL_CHECK', 'AI_REVISION_READY',"
    " 'MOCK_EXAM_READY')"
)


def _replace_check(table: str, name: str, condition: str) -> None:
    op.drop_constraint(op.f(f"ck_{table}_{name}"), table, type_="check")
    op.create_check_constraint(name, table, condition)


def upgrade() -> None:
    op.add_column("notifications", sa.Column("mock_exam_attempt_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_notifications_mock_exam_attempt_id_mock_exam_attempts"),
        "notifications",
        "mock_exam_attempts",
        ["mock_exam_attempt_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        op.f("ix_notifications_mock_exam_attempt_id"),
        "notifications",
        ["mock_exam_attempt_id"],
        postgresql_where=sa.text("mock_exam_attempt_id IS NOT NULL"),
    )
    _replace_check("notifications", "type", f"type IN {NOTIFICATION_TYPES_V16}")


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE type = 'MOCK_EXAM_READY'")
    _replace_check("notifications", "type", f"type IN {NOTIFICATION_TYPES_V13}")
    op.drop_index(op.f("ix_notifications_mock_exam_attempt_id"), table_name="notifications")
    op.drop_constraint(
        op.f("fk_notifications_mock_exam_attempt_id_mock_exam_attempts"),
        "notifications",
        type_="foreignkey",
    )
    op.drop_column("notifications", "mock_exam_attempt_id")

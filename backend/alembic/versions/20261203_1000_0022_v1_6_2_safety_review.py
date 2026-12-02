"""v1.6.2 AI safety review: IN_REVIEW status, admin notification type

- ai_safety_reports.status += IN_REVIEW (접수 → 검토 중 → 처리 완료)
- notifications.type += AI_SAFETY_REPORT (운영자에게 신고 접수 알림)

허용값 추가만 (이전 코드와 호환). downgrade: 새 값 행을 원복·삭제하고 허용값 원복.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-03 10:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0022"
down_revision: str | Sequence[str] | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOTIFICATION_TYPES_V16 = (
    "('REPORT_READY', 'TASK_RECOMMENDED', 'TASK_REMINDER', 'GOAL_CHECK', 'AI_REVISION_READY',"
    " 'MOCK_EXAM_READY')"
)
NOTIFICATION_TYPES_V162 = (
    "('REPORT_READY', 'TASK_RECOMMENDED', 'TASK_REMINDER', 'GOAL_CHECK', 'AI_REVISION_READY',"
    " 'MOCK_EXAM_READY', 'AI_SAFETY_REPORT')"
)
SAFETY_STATUS_V161 = "('OPEN', 'RESOLVED')"
SAFETY_STATUS_V162 = "('OPEN', 'IN_REVIEW', 'RESOLVED')"


def _replace_check(table: str, name: str, condition: str) -> None:
    op.drop_constraint(op.f(f"ck_{table}_{name}"), table, type_="check")
    op.create_check_constraint(name, table, condition)


def upgrade() -> None:
    _replace_check("notifications", "type", f"type IN {NOTIFICATION_TYPES_V162}")
    _replace_check("ai_safety_reports", "status", f"status IN {SAFETY_STATUS_V162}")


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE type = 'AI_SAFETY_REPORT'")
    op.execute("UPDATE ai_safety_reports SET status = 'OPEN' WHERE status = 'IN_REVIEW'")
    _replace_check("ai_safety_reports", "status", f"status IN {SAFETY_STATUS_V161}")
    _replace_check("notifications", "type", f"type IN {NOTIFICATION_TYPES_V16}")

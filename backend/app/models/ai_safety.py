"""v1.6.1 AI 안전 신고 (OpenAI Under-18 API guidance: monitoring·reporting·escalation).

- 자동(AUTO): Worker의 Moderation이 AI 출력 부적절·입력 자해 위험을 감지하면 남긴다
  (내용 원문은 저장하지 않고 감지 분류만).
- 학생(USER): AI 결과 화면의 '신고'로 남긴다. 운영자(ADMIN)는 목록에서 확인·처리한다.
"""

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_column
from app.models.enums import AiSafetyReason, AiSafetySource, AiSafetyStatus, AiSafetyTarget


class AiSafetyReport(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ai_safety_reports"
    __table_args__ = (
        Index("ix_ai_safety_reports_status", "status", "created_at"),
        Index("ix_ai_safety_reports_user", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"))
    source: Mapped[AiSafetySource] = mapped_column(enum_column(AiSafetySource, "source"))
    target_type: Mapped[AiSafetyTarget] = mapped_column(enum_column(AiSafetyTarget, "target_type"))
    target_id: Mapped[uuid.UUID | None]  # 대상 행 id (작업·요약·리포트·수정본·응시)
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ai_processing_jobs.id", ondelete="SET NULL")
    )
    reason: Mapped[AiSafetyReason] = mapped_column(enum_column(AiSafetyReason, "reason"))
    categories: Mapped[list[str]] = mapped_column(
        ARRAY(String(40)), server_default=text("'{}'::varchar[]"), default=list
    )
    note: Mapped[str | None] = mapped_column(String(500))  # 학생이 쓴 설명 (선택)
    status: Mapped[AiSafetyStatus] = mapped_column(
        enum_column(AiSafetyStatus, "status"),
        server_default=text("'OPEN'"),
        default=AiSafetyStatus.OPEN,
    )
    resolved_at: Mapped[datetime | None]
    resolution_note: Mapped[str | None] = mapped_column(String(500))

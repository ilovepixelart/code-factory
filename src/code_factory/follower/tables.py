"""The follower's table: the last queue plan per ticket (`''` when next up)."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from code_factory.platform.db.base import Base


class QueuePlanRow(Base):
    """A queued ticket's note: the cap that holds it, empty when it starts next."""

    __tablename__ = "follower_queue_plan"

    ticket_number: Mapped[int] = mapped_column(
        ForeignKey("tickets.number", ondelete="CASCADE"), primary_key=True
    )
    factory_id: Mapped[str] = mapped_column(Text, primary_key=True, server_default=text("''"))
    note: Mapped[str] = mapped_column(Text, server_default=text("''"))
    waiting_for_capacity: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    requires_owner: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    planned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PresenceRow(Base):
    """One bounded, non-secret capability report per installation."""

    __tablename__ = "factory_presence"
    factory_id: Mapped[str] = mapped_column(Text, primary_key=True)
    beat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    report: Mapped[str] = mapped_column(Text)

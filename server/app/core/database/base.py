from datetime import UTC, datetime
from typing import TYPE_CHECKING, ClassVar

from sqlalchemy import DateTime, Table, func, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.database.types import String

PRECISE_DATETIME = DateTime()


class Base(DeclarativeBase):
    type_annotation_map = {str: String()}
    if TYPE_CHECKING:
        __table__: ClassVar[Table]

    def __init__(self, **kwargs: object) -> None:
        timestamp = datetime.now(UTC).replace(tzinfo=None)
        if kwargs.get("created_at") is None:
            kwargs["created_at"] = timestamp
        if kwargs.get("updated_at") is None:
            kwargs["updated_at"] = timestamp
        self.registry.constructor(self, **kwargs)

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=text("(clock_timestamp() AT TIME ZONE 'UTC')"),
        sort_order=100,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=text("(clock_timestamp() AT TIME ZONE 'UTC')"),
        onupdate=func.timezone("UTC", func.clock_timestamp()),
        sort_order=101,
    )

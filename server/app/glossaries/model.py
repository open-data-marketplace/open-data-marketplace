from typing import Literal

from sqlalchemy import Boolean, Enum, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.database.base import Base
from app.core.database.types import String, Text


class Glossary(Base):
    __tablename__ = "glossary"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    # Collection intent survives an empty container and is shared by both catalogue contexts.
    is_collection: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    domain_id: Mapped[int] = mapped_column(
        ForeignKey("domain.id", name="fk_glossary_domain", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    glossary_owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="fk_glossary_owner", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status: Mapped[Literal["public", "private"]] = mapped_column(
        Enum("public", "private", name="glossary_status", validate_strings=True),
        nullable=False,
        default="public",
        server_default="public",
    )
    allow_incoming_cross_glossary_relationships: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    allow_outgoing_cross_glossary_relationships: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    glossary_parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("glossary.id", name="fk_glossary_parent", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    @validates("glossary_parent_id")
    def validate_parent(self, _key: str, parent_id: int | None) -> int | None:
        if parent_id is not None and parent_id == self.id:
            raise ValueError("A glossary cannot be its own parent")
        return parent_id

from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import JSON, String, Text


class TaxonomySourceMapping(Base):
    __tablename__ = "taxonomy_source_mapping"
    __table_args__ = (
        UniqueConstraint("glossary_id", "source_hash", name="uq_taxonomy_source"),
        UniqueConstraint(
            "glossary_id", "property_key", name="uq_taxonomy_property_key"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    glossary_id: Mapped[int] = mapped_column(
        ForeignKey("glossary.id", ondelete="CASCADE"), nullable=False
    )
    source_uri: Mapped[str] = mapped_column(Text, nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    term_id: Mapped[int | None] = mapped_column(
        ForeignKey("business_term.id", ondelete="RESTRICT")
    )
    relationship_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("relationship_type.id", ondelete="RESTRICT")
    )
    property_key: Mapped[str | None] = mapped_column(String(64))
    property_kind: Mapped[str | None] = mapped_column(String(16))
    domains: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    ranges: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

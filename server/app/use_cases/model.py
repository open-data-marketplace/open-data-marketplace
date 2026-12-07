from datetime import datetime
from typing import TYPE_CHECKING, Literal

from sqlalchemy import (
    CheckConstraint,
    Enum,
    ForeignKey,
    Index,
    UniqueConstraint,
    func,
    literal_column,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import PRECISE_DATETIME, Base
from app.core.database.types import String, Text
from app.use_cases.strategic_definitions import (
    DRIVER_CODE_CHECK,
    JUSTIFICATION_CHECK,
    StrategicImportance,
)

if TYPE_CHECKING:
    from app.users.model import User


class UseCase(Base):
    __tablename__ = "use_case"
    __table_args__ = (
        CheckConstraint(
            JUSTIFICATION_CHECK, name="ck_use_case_strategic_justification"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    business_objective: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[Literal["offensive", "defensive"]] = mapped_column(
        Enum("offensive", "defensive", name="use_case_type", validate_strings=True),
        nullable=False,
    )
    use_case_owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="fk_use_case_owner", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    domain_id: Mapped[int] = mapped_column(
        ForeignKey("domain.id", name="fk_use_case_domain", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status: Mapped[Literal["proposed", "active", "retired"]] = mapped_column(
        Enum(
            "proposed",
            "active",
            "retired",
            name="use_case_status",
            validate_strings=True,
        ),
        nullable=False,
        server_default="proposed",
    )

    # Historical records stay unclassified until an authorized person makes a strategic assessment.
    strategic_importance: Mapped[StrategicImportance | None] = mapped_column(
        Enum(
            StrategicImportance,
            values_callable=lambda values: [value.value for value in values],
            name="use_case_strategic_importance",
            validate_strings=True,
        ),
        index=True,
    )
    strategic_justification: Mapped[str | None] = mapped_column(Text)
    strategic_assessed_at: Mapped[datetime | None] = mapped_column(PRECISE_DATETIME)
    strategic_assessed_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id", name="fk_use_case_strategic_assessor", ondelete="SET NULL"
        ),
        index=True,
    )
    strategic_assessed_by: Mapped["User | None"] = relationship(
        foreign_keys=[strategic_assessed_by_user_id], lazy="joined"
    )
    strategy_links: Mapped[list["UseCaseStrategicDriver"]] = relationship(
        back_populates="use_case", cascade="all, delete-orphan", lazy="selectin"
    )

    @property
    def strategic_driver_codes(self) -> list[str]:
        # Expose stable codes without asking clients to understand the association table.
        return sorted(link.driver.code for link in self.strategy_links)


# These indexes support bounded semantic keyword discovery without changing Use Case ownership or state.
Index(
    "ix_use_case_keyword_text",
    # Preserve PostgreSQL's canonical casts/grouping so schema checks do not rebuild an equivalent index.
    literal_column(
        "marketplace_search_key(((((name::text || ' '::text) || description) || ' '::text) || business_objective) COLLATE \"C\")"
    ).label("keyword_text"),
    postgresql_using="gin",
    postgresql_ops={"keyword_text": "public.gin_trgm_ops"},
    _table=UseCase.__table__,
)
Index("ix_use_case_keyword_exact_name", func.lower(UseCase.name))


UseCaseActivityType = Literal["manual", "automated", "ai_agentic", "hybrid"]
ACTIVITY_NAME_UNIQUE_INDEX = "uq_use_case_activity_normalized_name"


class UseCaseActivity(Base):
    # An Activity identifies a distinct piece of work within one Use Case.
    __tablename__ = "use_case_activity"
    __table_args__ = (
        CheckConstraint(
            "name COLLATE \"C\" ~ '[^[:space:]]'", name="ck_use_case_activity_name"
        ),
        CheckConstraint(
            "description COLLATE \"C\" ~ '[^[:space:]]'",
            name="ck_use_case_activity_description",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    use_case_id: Mapped[int] = mapped_column(
        ForeignKey("use_case.id", name="fk_use_case_activity_case", ondelete="CASCADE"),
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text)
    activity_type: Mapped[UseCaseActivityType | None] = mapped_column(
        Enum(
            "manual",
            "automated",
            "ai_agentic",
            "hybrid",
            name="use_case_activity_type",
            validate_strings=True,
        )
    )

    # Store only an explicit assignment so inherited ownership follows the Use Case.
    owner_override_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_use_case_activity_owner", ondelete="SET NULL"),
        index=True,
    )
    use_case: Mapped[UseCase] = relationship()

    @property
    def owner_id(self) -> int:
        # Use the current Use Case Owner whenever the Activity has no override.
        if self.owner_override_id is not None:
            return self.owner_override_id
        return self.use_case.use_case_owner_id


Index(
    ACTIVITY_NAME_UNIQUE_INDEX,
    UseCaseActivity.use_case_id,
    func.lower(func.btrim(UseCaseActivity.name)),
    unique=True,
)


class StrategicDriver(Base):
    # A fixed reference catalogue makes every assignment refer to a registered business motivation.
    __tablename__ = "strategic_driver"
    __table_args__ = (
        UniqueConstraint("code", name="uq_strategic_driver_code"),
        CheckConstraint(DRIVER_CODE_CHECK, name="ck_strategic_driver_code"),
    )
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64, collation="C"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)


class UseCaseStrategicDriver(Base):
    # Explicit associations retain normal change-audit receipts as drivers are added or removed.
    __tablename__ = "use_case_strategic_driver"
    __table_args__ = (
        UniqueConstraint(
            "use_case_id", "strategic_driver_id", name="uq_use_case_strategic_driver"
        ),
        Index("ix_strategic_driver_use_case", "strategic_driver_id", "use_case_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    use_case_id: Mapped[int] = mapped_column(
        ForeignKey(
            "use_case.id", name="fk_use_case_strategic_driver_case", ondelete="CASCADE"
        ),
        nullable=False,
    )
    strategic_driver_id: Mapped[int] = mapped_column(
        ForeignKey(
            "strategic_driver.id",
            name="fk_use_case_strategic_driver_driver",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    use_case: Mapped[UseCase] = relationship(back_populates="strategy_links")
    driver: Mapped[StrategicDriver] = relationship(lazy="joined")


class UseCaseBusinessTerm(Base):
    """A Use Case uses the meaning of a stable Business Term identity."""

    __tablename__ = "use_case_business_term"
    __table_args__ = (
        UniqueConstraint(
            "use_case_id", "business_term_id", name="uq_use_case_term_pair"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    use_case_id: Mapped[int] = mapped_column(
        ForeignKey("use_case.id", name="fk_use_case_term_use_case", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    business_term_id: Mapped[int] = mapped_column(
        ForeignKey(
            "business_term.id", name="fk_use_case_term_term", ondelete="RESTRICT"
        ),
        nullable=False,
        index=True,
    )

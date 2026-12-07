"""Fixed confidentiality definitions and directly assigned governance metadata.

Polymorphic targets have no database FK. Checked services establish existence
and administrator authority; deletion workflows clean up direct assignments.
Effective classifications are calculated by the service and never stored here.
"""

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    UniqueConstraint,
    event,
    inspect,
    text,
)
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Mapped, Mapper, mapped_column, relationship, validates

from app.classifications.definitions import (
    DEFINITION_CHECK,
    TARGET_TYPE_CHECK,
    ClassificationTargetType,
    validate_definition,
)
from app.core.database.base import Base
from app.core.database.types import SensitiveString as String
from app.core.database.types import SensitiveText as Text
from app.users.model import User


class Classification(Base):
    # Four fixed rows define confidentiality; integer IDs follow other reference tables.
    __tablename__ = "classifications"
    __table_args__ = (
        UniqueConstraint("code", name="uq_classifications_code"),
        UniqueConstraint("rank", name="uq_classifications_rank"),
        CheckConstraint("rank > 0", name="ck_classifications_rank"),
        CheckConstraint(DEFINITION_CHECK, name="ck_classifications_definition"),
    )
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    rank: Mapped[int] = mapped_column(nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    assignments: Mapped[list["ClassificationAssignment"]] = relationship(
        back_populates="classification", lazy="raise", passive_deletes="all"
    )


class ClassificationAssignment(Base):
    # A single direct decision per target leaves future inherited decisions independent.
    __tablename__ = "classification_assignments"
    __table_args__ = (
        UniqueConstraint(
            "target_type", "target_id", name="uq_classification_assignments_target"
        ),
        CheckConstraint(TARGET_TYPE_CHECK, name="ck_classification_assignments_type"),
        CheckConstraint(
            "target_id > 0", name="ck_classification_assignments_target_id"
        ),
        CheckConstraint(
            "row_version > 0", name="ck_classification_assignments_version"
        ),
        Index("ix_classification_assignments_classification", "classification_id"),
        Index("ix_classification_assignments_creator", "created_by"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    classification_id: Mapped[int] = mapped_column(
        ForeignKey(
            "classifications.id",
            name="fk_classification_assignments_classification",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    target_type: Mapped[str] = mapped_column(String(50), nullable=False)
    # BIGINT accommodates Tags as well as the INTEGER asset, product and CDE identifiers.
    target_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_by: Mapped[int] = mapped_column(
        ForeignKey(
            "users.id",
            name="fk_classification_assignments_creator",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    row_version: Mapped[int] = mapped_column(
        nullable=False, default=1, server_default=text("1")
    )
    __mapper_args__ = {"version_id_col": row_version}
    classification: Mapped[Classification] = relationship(
        back_populates="assignments", lazy="raise"
    )
    creator: Mapped[User] = relationship(foreign_keys=[created_by], lazy="raise")

    @validates("target_type")
    def validate_target_type(self, _key: str, value: str) -> str:
        # Caller-supplied targets must use the exact supported enterprise vocabulary.
        return ClassificationTargetType(value).value

    @validates("target_id")
    def validate_target_id(self, _key: str, value: int) -> int:
        # Targets represent persisted identities, not unallocated or sentinel records.
        if isinstance(value, bool) or value <= 0:
            raise ValueError("Classification target ID must be positive")
        return value


@event.listens_for(Classification, "before_insert")
def validate_fixed_definition(
    _mapper: Mapper, _connection: Connection, row: Classification
) -> None:
    # Validate the complete tuple once all constructor fields have been supplied.
    validate_definition(row.code, row.name, row.rank)


@event.listens_for(Classification, "before_update")
def protect_fixed_definition(
    _mapper: Mapper, _connection: Connection, row: Classification
) -> None:
    # Reference-data changes require a deliberate migration rather than ordinary ORM edits.
    if any(
        inspect(row).attrs[field].history.has_changes()
        for field in ("id", "code", "name", "rank", "description", "created_at")
    ):
        raise ValueError(
            "Classification definitions are application-managed and immutable"
        )


@event.listens_for(Classification, "before_delete")
def retain_fixed_definition(
    _mapper: Mapper, _connection: Connection, _row: Classification
) -> None:
    # Removing even an unused definition would make the enterprise vocabulary incomplete.
    raise ValueError("Classification definitions cannot be deleted through the ORM")

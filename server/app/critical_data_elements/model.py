"""Durable, uniquely scoped Critical Data Element designations."""

from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    UniqueConstraint,
    event,
    inspect,
    text,
)
from sqlalchemy.orm import Mapped, Mapper, mapped_column, relationship

from app.business_terms.models.term import BusinessTerm
from app.core.database.base import Base
from app.core.database.types import Text
from app.critical_data_elements.enums import CDEStatus, Criticality
from app.domains.model import Domain
from app.users.model import User


class CriticalDataElement(Base):
    # A retired designation keeps its unique scope; reactivation always reuses this identity.
    __tablename__ = "critical_data_elements"
    __table_args__ = (
        UniqueConstraint("business_term_id", "scope_key", name="uq_cde_term_scope"),
        CheckConstraint(
            "data_domain_id IS NULL OR data_domain_id > 0",
            name="ck_cde_domain_positive",
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(justification)) BETWEEN 1 AND 10000",
            name="ck_cde_justification",
        ),
        CheckConstraint("row_version > 0", name="ck_cde_row_version"),
        CheckConstraint(
            "status <> 'APPROVED' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)",
            name="ck_cde_approved",
        ),
        CheckConstraint(
            "(approved_by IS NULL) = (approved_at IS NULL)", name="ck_cde_approval_pair"
        ),
        CheckConstraint(
            "status <> 'PROPOSED' OR approved_by IS NULL",
            name="ck_cde_proposal_approval",
        ),
        CheckConstraint(
            "(status = 'RETIRED' AND retired_by IS NOT NULL AND retired_at IS NOT NULL) OR (status <> 'RETIRED' AND retired_by IS NULL AND retired_at IS NULL)",
            name="ck_cde_retirement",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    business_term_id: Mapped[int] = mapped_column(
        ForeignKey("business_term.id", name="fk_cde_term", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    data_domain_id: Mapped[int | None] = mapped_column(
        ForeignKey("domain.id", name="fk_cde_domain", ondelete="RESTRICT"), index=True
    )
    # Zero cannot be a domain scope, closing MySQL's multiple-NULL unique-index loophole.
    scope_key: Mapped[int] = mapped_column(
        Integer, Computed("coalesce(data_domain_id, 0)", persisted=True)
    )
    criticality: Mapped[Criticality] = mapped_column(
        Enum(Criticality, name="cde_criticality", validate_strings=True),
        nullable=False,
        index=True,
    )
    justification: Mapped[str] = mapped_column(Text, nullable=False)
    business_impact: Mapped[str | None] = mapped_column(Text)
    owner_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_cde_owner", ondelete="RESTRICT"), index=True
    )
    steward_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_cde_steward", ondelete="RESTRICT"), index=True
    )
    status: Mapped[CDEStatus] = mapped_column(
        Enum(CDEStatus, name="cde_status", validate_strings=True),
        nullable=False,
        default=CDEStatus.PROPOSED,
        server_default="PROPOSED",
        index=True,
    )
    approved_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_cde_approver", ondelete="RESTRICT"), index=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime)
    retired_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_cde_retirer", ondelete="RESTRICT"), index=True
    )
    retired_at: Mapped[datetime | None] = mapped_column(DateTime)
    review_date: Mapped[date | None] = mapped_column(Date, index=True)
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="fk_cde_creator", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    row_version: Mapped[int] = mapped_column(
        nullable=False, default=1, server_default=text("1")
    )
    __mapper_args__ = {"version_id_col": row_version}
    business_term: Mapped[BusinessTerm] = relationship(
        back_populates="cde_designations", lazy="raise"
    )
    data_domain: Mapped[Domain | None] = relationship(lazy="raise")
    owner: Mapped[User | None] = relationship(foreign_keys=[owner_id], lazy="raise")
    steward: Mapped[User | None] = relationship(foreign_keys=[steward_id], lazy="raise")
    approver: Mapped[User | None] = relationship(
        foreign_keys=[approved_by], lazy="raise"
    )

    @property
    def is_enterprise(self) -> bool:
        # Enterprise and domain designations coexist; neither implies inheritance.
        return self.data_domain_id is None

    @property
    def scope(self) -> str:
        # Scope is derived from the authoritative nullable domain reference.
        return "ENTERPRISE" if self.is_enterprise else "DOMAIN"


@event.listens_for(CriticalDataElement, "before_update")
def protect_identity(
    _mapper: Mapper, _connection: object, row: CriticalDataElement
) -> None:
    # Scope and creation attribution cannot be changed through ordinary ORM writes either.
    state = inspect(row)
    if any(
        state.attrs[field].history.has_changes()
        for field in ("business_term_id", "data_domain_id", "created_by", "created_at")
    ):
        raise ValueError("CDE scope, Business Term and creation metadata are immutable")


@event.listens_for(CriticalDataElement, "before_delete")
def retain_designation(
    _mapper: Mapper, _connection: object, _row: CriticalDataElement
) -> None:
    # Governance history survives normal maintenance; retirement is the supported removal operation.
    raise ValueError("CDE designations must be retired rather than deleted")

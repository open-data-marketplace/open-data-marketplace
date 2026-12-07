from datetime import datetime
from typing import TYPE_CHECKING, get_args

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base
from app.core.database.types import String, Text
from app.data_use_contracts.status import DataUseContractApprovalStatus

if TYPE_CHECKING:
    from app.data_products.model import DataProduct
    from app.data_use_contracts.models.contract import DataUseContract
    from app.users.model import User


class DataUseContractDataProduct(Base):
    """The responsible owner and decision for one product usage in a contract."""

    __tablename__ = "data_use_contract_data_product"
    __table_args__ = (
        ForeignKeyConstraint(
            ["data_use_contract_id", "decision_revision_id"],
            [
                "data_use_contract_revision.data_use_contract_id",
                "data_use_contract_revision.id",
            ],
            name="fk_duc_product_decision_revision",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "data_use_contract_id",
            "data_product_id",
            name="uq_data_use_contract_data_product_pair",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    data_use_contract_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_use_contract.id",
            name="fk_duc_data_product_contract",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )
    data_product_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_product.id",
            name="fk_duc_data_product_product",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    data_product_owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="fk_duc_data_product_owner", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    approval_status: Mapped[DataUseContractApprovalStatus] = mapped_column(
        Enum(
            *get_args(DataUseContractApprovalStatus),
            name="data_use_contract_approval_status",
            validate_strings=True,
        ),
        nullable=False,
        default="pending",
        server_default="pending",
        index=True,
    )
    approval_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_or_rejected_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    decision_actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id", name="fk_duc_data_product_decision_actor", ondelete="RESTRICT"
        ),
        nullable=True,
        index=True,
    )
    is_admin_override: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    # Existing decision actor, state and date remain the approval metadata.
    decision_revision_id: Mapped[int | None] = mapped_column(index=True)
    approved_scope_hash: Mapped[str | None] = mapped_column(String(64))

    data_use_contract: Mapped["DataUseContract"] = relationship(
        back_populates="data_products"
    )
    data_product: Mapped["DataProduct"] = relationship(
        back_populates="contract_associations"
    )
    data_product_owner: Mapped["User"] = relationship(
        foreign_keys=[data_product_owner_id]
    )
    decision_actor: Mapped["User | None"] = relationship(
        foreign_keys=[decision_actor_user_id]
    )

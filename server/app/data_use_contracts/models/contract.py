from datetime import date, datetime
from typing import TYPE_CHECKING, get_args

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    SQLColumnExpression,
    select,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base
from app.core.database.types import SensitiveString, String, Text
from app.data_use_contracts.status import (
    DataUseContractStatus,
    DeploymentState,
    RequestRiskLevel,
)
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User

if TYPE_CHECKING:
    from app.data_use_contracts.models.data_product import DataUseContractDataProduct


class DataUseContract(Base):
    __tablename__ = "data_use_contract"
    __table_args__ = (
        CheckConstraint(
            "deployment_state IN ('queued', 'deploying', 'retry_scheduled', 'blocked', 'deployed')",
            name="ck_data_use_contract_deployment_state",
        ),
        *(
            ForeignKeyConstraint(
                ["id", field],
                [
                    "data_use_contract_revision.data_use_contract_id",
                    "data_use_contract_revision.id",
                ],
                name=f"fk_duc_{label}_revision",
                ondelete="RESTRICT",
                use_alter=True,
            )
            for label, field in (
                ("current", "current_revision_id"),
                ("effective", "effective_revision_id"),
                ("implemented", "implemented_revision_id"),
            )
        ),
        CheckConstraint(
            "request_risk IN ('low', 'medium', 'high')",
            name="ck_data_use_contract_request_risk",
        ),
        CheckConstraint(
            "end_date IS NULL OR end_date >= start_date",
            name="ck_data_use_contract_date_range",
        ),
        CheckConstraint(
            "(requested_by_user_id IS NOT NULL) <> (requested_by_agent_id IS NOT NULL)",
            name="ck_contract_requester_identity",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    use_case_activity_id: Mapped[int] = mapped_column(
        ForeignKey(
            "use_case_activity.id",
            name="fk_data_use_contract_activity",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    request_risk: Mapped[RequestRiskLevel | None] = mapped_column(SensitiveString(6))
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    justification: Mapped[str] = mapped_column(Text, nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[DataUseContractStatus] = mapped_column(
        Enum(
            *get_args(DataUseContractStatus),
            name="data_use_contract_status",
            validate_strings=True,
        ),
        nullable=False,
        default="proposed",
        server_default="proposed",
        index=True,
    )
    requested_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id", name="fk_data_use_contract_requested_by", ondelete="RESTRICT"
        ),
        nullable=True,
        index=True,
    )
    # Keep the independent requester and its submitted display name for owner review.
    requested_by_agent_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "external_agent.id", name="fk_contract_agent_requester", ondelete="RESTRICT"
        ),
        index=True,
    )
    requested_by_agent_name: Mapped[str | None] = mapped_column(String(255))

    # Separate latest evidence, approved terms and deployed access without inferring transitions.
    current_revision_id: Mapped[int | None] = mapped_column(index=True)
    effective_revision_id: Mapped[int | None] = mapped_column(index=True)
    implemented_revision_id: Mapped[int | None] = mapped_column(index=True)
    # The effective revision identifies the work item until Unity Catalog verifies implementation.
    deployment_state: Mapped[DeploymentState | None] = mapped_column(
        SensitiveString(16)
    )
    deployment_attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    deployment_next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime)
    deployment_lease_until: Mapped[datetime | None] = mapped_column(DateTime)
    deployment_error: Mapped[str | None] = mapped_column(SensitiveString(32))
    # Record attempted and verified destinations so a retry can retire superseded views.
    unity_view_targets: Mapped[list[dict[str, int | str]] | None] = mapped_column(JSON)
    # This flag is set only inside the atomic administrator deletion transaction.
    deletion_pending: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )

    use_case_activity: Mapped[UseCaseActivity] = relationship()
    requested_by: Mapped["User | None"] = relationship()
    data_products: Mapped[list["DataUseContractDataProduct"]] = relationship(
        back_populates="data_use_contract",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    @property
    def use_case(self) -> UseCase:
        # A contract's business context always follows its selected Activity.
        return self.use_case_activity.use_case

    @hybrid_property
    def use_case_id(self) -> int:
        # Keep Use Case reporting and links derived from the same Activity association.
        return self.use_case_activity.use_case_id

    @use_case_id.inplace.expression
    @classmethod
    def _use_case_id_expression(cls) -> SQLColumnExpression[int]:
        # Resolve the parent in queries without duplicating its identity in contract storage.
        return (
            select(UseCaseActivity.use_case_id)
            .where(UseCaseActivity.id == cls.use_case_activity_id)
            .correlate_except(UseCaseActivity)
            .scalar_subquery()
        )

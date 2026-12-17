"""Preserve independent agent publication attribution on immutable Term history."""

import sqlalchemy as sa
from alembic import op

revision = "pg_0011_agent_term_publication"
down_revision = "pg_0010_agent_term_authorship"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing human/application publishers remain untouched; new agent publication records its own identity.
    op.add_column(
        "business_term_revision",
        sa.Column("publisher_agent_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_term_revision_publisher_agent",
        "business_term_revision",
        "external_agent",
        ["publisher_agent_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    # Reversal must never discard durable publication provenance, including on superseded revisions.
    if op.get_context().as_sql:
        raise RuntimeError(
            "Agent publication downgrade requires online retained-history validation"
        )
    # Keep concurrent publishers from adding provenance after the retention check but before the column is removed.
    op.execute("LOCK TABLE business_term_revision IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM business_term_revision WHERE publisher_agent_id IS NOT NULL)"
        )
    ):
        raise RuntimeError(
            "Cannot downgrade while agent-published Term revisions exist"
        )
    op.drop_constraint(
        "fk_term_revision_publisher_agent", "business_term_revision", type_="foreignkey"
    )
    op.drop_column("business_term_revision", "publisher_agent_id")

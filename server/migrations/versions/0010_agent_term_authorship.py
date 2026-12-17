"""Attribute first Term drafts to independent agents without changing existing authors."""

import sqlalchemy as sa
from alembic import op

revision = "pg_0010_agent_term_authorship"
down_revision = "pg_0009_merge_application_access"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing human/application revisions keep their author; new agent drafts use a separate identity.
    op.add_column(
        "business_term_revision",
        sa.Column("creator_agent_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_term_revision_creator_agent",
        "business_term_revision",
        "external_agent",
        ["creator_agent_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.drop_constraint(
        "ck_term_revision_creator_actor", "business_term_revision", type_="check"
    )
    op.create_check_constraint(
        "ck_term_revision_creator_actor",
        "business_term_revision",
        "num_nonnulls(created_by_id, creator_application_id, creator_agent_id) = 1",
    )


def downgrade() -> None:
    # Never discard durable agent attribution or invent a human/application author on rollback.
    if op.get_context().as_sql:
        raise RuntimeError(
            "Agent authorship downgrade requires online retained-history validation"
        )
    connection = op.get_bind()
    if connection.scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM business_term_revision WHERE creator_agent_id IS NOT NULL)"
        )
    ):
        raise RuntimeError("Cannot downgrade while agent-authored Term revisions exist")
    op.drop_constraint(
        "ck_term_revision_creator_actor", "business_term_revision", type_="check"
    )
    op.create_check_constraint(
        "ck_term_revision_creator_actor",
        "business_term_revision",
        "(created_by_id IS NOT NULL) <> (creator_application_id IS NOT NULL)",
    )
    op.drop_constraint(
        "fk_term_revision_creator_agent", "business_term_revision", type_="foreignkey"
    )
    op.drop_column("business_term_revision", "creator_agent_id")

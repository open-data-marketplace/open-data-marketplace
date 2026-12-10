"""Join retained application access and Product/Tag migration histories."""

revision = "pg_0009_merge_application_access"
down_revision = (
    "pg_0008_canonical_tag_names",
    "pg_0006_application_permissions",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Both parent branches already carry their own schema and access preservation changes.
    pass


def downgrade() -> None:
    # Unjoining the ledger leaves each parent's own data-preserving reversal rules in control.
    pass

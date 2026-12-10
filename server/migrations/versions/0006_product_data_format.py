"""Persist the data format separately from business product type."""

import sqlalchemy as sa
from alembic import op

revision = "pg_0006_product_data_format"
down_revision = "pg_0005_reference_data"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The default backfills historical Products and keeps older writers compatible.
    op.add_column(
        "data_product",
        sa.Column(
            "data_format", sa.String(16), nullable=False, server_default="structured"
        ),
    )
    op.create_check_constraint(
        "ck_product_data_format",
        "data_product",
        "data_format IN ('structured', 'unstructured')",
    )


def downgrade() -> None:
    # Dropping the discriminator would make existing OKF memberships look structured.
    op.execute("""DO $$ BEGIN IF EXISTS (
        SELECT 1 FROM data_product WHERE data_format = 'unstructured'
    ) THEN RAISE EXCEPTION 'Cannot downgrade with unstructured data products'; END IF; END $$""")
    op.drop_constraint("ck_product_data_format", "data_product", type_="check")
    op.drop_column("data_product", "data_format")

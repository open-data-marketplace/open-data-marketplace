"""Preserve existing application Asset discovery when separating its read grant."""

from alembic import op

revision = "pg_0006_application_permissions"
down_revision = "pg_0005_reference_data"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Earlier applications read Assets through Product-read authority; preserve exactly that access.
    op.execute("""
        UPDATE external_agent
        SET permissions = permissions || '["asset_read"]'::jsonb
        WHERE client_type = 'external_application'
          AND permissions ? 'data_product_get'
          AND NOT permissions ? 'asset_read'
    """)


def downgrade() -> None:
    # Older code cannot represent independent Asset reads or selective publication grants.
    # Refuse a lossy reinterpretation of retained application access.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM external_agent WHERE client_type = 'external_application') THEN
                RAISE EXCEPTION 'Cannot downgrade application API permissions while application identities exist';
            END IF;
        END $$
    """)

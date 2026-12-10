"""Preserve direct source tag values and manual assignment ownership."""

import sqlalchemy as sa
from alembic import op

revision = "pg_0007_source_tag_assignments"
down_revision = "pg_0006_product_data_format"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Validate the existing registry before changing its comparison rules.
    op.execute("""DO $$ BEGIN IF EXISTS (
        SELECT name COLLATE "C" FROM tags GROUP BY 1 HAVING count(*) > 1
    ) THEN RAISE EXCEPTION 'Duplicate tag names must be resolved first'; END IF; END $$""")
    op.execute('ALTER TABLE tags ALTER COLUMN name TYPE varchar(256) COLLATE "C"')
    op.add_column("tag_assignments", sa.Column("source_system_id", sa.Integer()))
    op.add_column("tag_assignments", sa.Column("value", sa.Text()))
    op.create_foreign_key(
        "fk_tag_assignments_source",
        "tag_assignments",
        "source_system",
        ["source_system_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_check_constraint(
        "ck_tag_assignments_source_target",
        "tag_assignments",
        "source_system_id IS NULL OR (entity_type = 'data_asset' AND assigned_by IS NULL)",
    )
    op.drop_constraint("uq_tag_assignments_target", "tag_assignments", type_="unique")
    op.create_unique_constraint(
        "uq_tag_assignments_target",
        "tag_assignments",
        ["tag_id", "entity_type", "entity_id", "source_system_id"],
        postgresql_nulls_not_distinct=True,
    )
    op.create_index(
        "ix_tag_assignments_source_entity",
        "tag_assignments",
        ["source_system_id", "entity_id"],
        postgresql_where=sa.text("source_system_id IS NOT NULL"),
    )


def downgrade() -> None:
    # Refuse to discard source provenance or merge formerly distinct registry names.
    op.execute("""DO $$ BEGIN IF EXISTS (
        SELECT 1 FROM tag_assignments WHERE source_system_id IS NOT NULL
    ) OR EXISTS (
        SELECT 1 FROM tags WHERE char_length(name) > 100
    ) OR EXISTS (
        SELECT name COLLATE marketplace_as_ci FROM tags GROUP BY 1 HAVING count(*) > 1
    ) THEN RAISE EXCEPTION 'Cannot downgrade with incompatible source tags'; END IF; END $$""")
    op.drop_index("ix_tag_assignments_source_entity", table_name="tag_assignments")
    op.drop_constraint("uq_tag_assignments_target", "tag_assignments", type_="unique")
    op.create_unique_constraint(
        "uq_tag_assignments_target",
        "tag_assignments",
        ["tag_id", "entity_type", "entity_id"],
    )
    op.drop_constraint(
        "ck_tag_assignments_source_target", "tag_assignments", type_="check"
    )
    op.drop_constraint(
        "fk_tag_assignments_source", "tag_assignments", type_="foreignkey"
    )
    op.drop_column("tag_assignments", "value")
    op.drop_column("tag_assignments", "source_system_id")
    op.execute(
        "ALTER TABLE tags ALTER COLUMN name TYPE varchar(100) COLLATE marketplace_as_ci"
    )

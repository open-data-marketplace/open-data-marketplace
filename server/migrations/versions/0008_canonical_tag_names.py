"""Consolidate case variants into one lowercase Marketplace Tag."""

from alembic import op

revision = "pg_0008_canonical_tag_names"
down_revision = "pg_0007_source_tag_assignments"
branch_labels = None
depends_on = None

NORMALIZED = 'lower(btrim(name) COLLATE marketplace_as_ci) COLLATE "C"'


def upgrade() -> None:
    # Preserve the oldest definition and keep the original direct links wherever possible.
    op.execute(
        "LOCK TABLE tags, tag_assignments, classification_assignments IN SHARE ROW EXCLUSIVE MODE"
    )
    op.execute(f"""
        CREATE TEMP TABLE canonical_tags ON COMMIT DROP AS
        SELECT id, min(id) OVER (PARTITION BY {NORMALIZED}) AS canonical_id
        FROM tags
    """)
    op.execute("""
        WITH ranked AS (
            SELECT a.id, row_number() OVER (
                PARTITION BY m.canonical_id, a.entity_type, a.entity_id, a.source_system_id
                ORDER BY (a.value IS NULL), a.updated_at DESC, a.id
            ) AS position
            FROM tag_assignments a JOIN canonical_tags m ON m.id = a.tag_id
        )
        DELETE FROM tag_assignments a USING ranked r WHERE a.id = r.id AND r.position > 1
    """)
    op.execute("""
        UPDATE tag_assignments a SET tag_id = m.canonical_id
        FROM canonical_tags m WHERE a.tag_id = m.id AND m.id <> m.canonical_id
    """)
    # Keep the strongest classification if formerly independent variants disagree.
    op.execute("""
        WITH ranked AS (
            SELECT a.id, row_number() OVER (
                PARTITION BY m.canonical_id ORDER BY c.rank DESC, a.id
            ) AS position
            FROM classification_assignments a JOIN canonical_tags m ON m.id = a.target_id
            JOIN classifications c ON c.id = a.classification_id
            WHERE a.target_type = 'TAG'
        )
        DELETE FROM classification_assignments a USING ranked r
        WHERE a.id = r.id AND r.position > 1
    """)
    op.execute("""
        UPDATE classification_assignments a SET target_id = m.canonical_id
        FROM canonical_tags m
        WHERE a.target_type = 'TAG' AND a.target_id = m.id AND m.id <> m.canonical_id
    """)
    op.execute(
        "DELETE FROM tags t USING canonical_tags m WHERE t.id = m.id AND m.id <> m.canonical_id"
    )
    op.execute(
        f"UPDATE tags SET name = {NORMALIZED} WHERE name IS DISTINCT FROM ({NORMALIZED})"
    )
    op.create_check_constraint(
        "ck_tags_canonical_name", "tags", f"name = ({NORMALIZED})"
    )


def downgrade() -> None:
    # Removing the constraint cannot reconstruct the original case variants.
    op.drop_constraint("ck_tags_canonical_name", "tags", type_="check")

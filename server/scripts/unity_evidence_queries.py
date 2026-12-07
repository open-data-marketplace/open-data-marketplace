"""Bounded read-only evidence queries; expected metadata remains independently provider-derived."""

from sqlalchemy import Connection, text
from sqlalchemy.engine import RowMapping

# Select immutable input ranges first; unique points prevent stale run estimates expanding a verifier join.
OBSERVATION_CLAIMS = """
WITH chosen AS MATERIALIZED (
 SELECT id,identity_key FROM source_staged_observation
 WHERE run_id::bigint=:run AND epoch=:epoch AND (identity_key,id)>(:key COLLATE "C",:cursor)
 ORDER BY identity_key,id LIMIT :limit
)
SELECT s.*,chosen.identity_key,ch.change_id,ch.category,ch.reason,ch.matched_asset_id,ch.applied_asset_id,ch.verified
FROM chosen
CROSS JOIN LATERAL (
 SELECT id,locator,provider_identity,object_type,parent_locator,parent_identity,payload,payload_hash
 FROM source_staged_observation WHERE id=chosen.id LIMIT 1
) s
LEFT JOIN LATERAL (
 WITH point AS MATERIALIZED (
  SELECT id change_id,run_id claim_run,epoch claim_epoch,category,reason,matched_asset_id,applied_asset_id,verified
  FROM source_staged_change WHERE observation_id+0=s.id AND observation_id IS NOT NULL
   AND key=('o:'||observation_id::text) COLLATE "C" LIMIT 1
 ) SELECT * FROM point WHERE claim_run=:run AND claim_epoch=:epoch
) ch ON true ORDER BY chosen.identity_key,chosen.id
"""

# This witness is a committed applied ID, not a provisional match; isolate the run predicate from run-only lookup indexes.
OBSERVED_TARGETS = """
WITH chosen AS MATERIALIZED (
 SELECT id,last_seen_at,assignment_resolved_at FROM asset
 WHERE source_system_id=:source AND id>:cursor ORDER BY id LIMIT :limit
)
SELECT a.id,a.last_seen_at,a.assignment_resolved_at,
 EXISTS(SELECT 1 FROM source_staged_change c
 WHERE c.run_id+0=:run AND c.epoch=:epoch AND c.applied_asset_id=a.id
 AND c.category NOT IN ('conflicting','withheld')) observed
FROM chosen a ORDER BY a.id
"""


def replica_inventory(
    db: Connection, source_id: int, suffix: str
) -> tuple[list[RowMapping], list[RowMapping], list[RowMapping]]:
    # Independent reconciliation reads one replica at a time; bound source candidates before wide metadata/link joins.
    assets: list[RowMapping] = []
    attributes: list[RowMapping] = []
    relationships: list[RowMapping] = []
    cursor = 0
    args = {"source": source_id, "suffix": "%" + suffix.replace("_", "\\_")}
    while True:
        candidates = list(
            db.scalars(
                text(
                    "SELECT id FROM asset WHERE source_system_id=:source AND id>:cursor ORDER BY id LIMIT 1000"
                ),
                {**args, "cursor": cursor},
            )
        )
        if not candidates:
            break
        selected = (
            db.execute(
                text("""SELECT a.id,t.code AS kind,a.name,a.description,a.status,a.external_id,a.external_qualified_name,a.metadata_json,a.scan_eligible,a.effective_data_domain_id,a.data_domain_id,a.data_owner_id,a.first_discovered_at,a.last_seen_at,a.metadata_updated_at,a.created_at,a.updated_at
        FROM asset a JOIN asset_type t ON t.id=a.asset_type_id WHERE a.id=ANY(:ids) AND a.source_system_id=:source AND split_part(a.external_qualified_name COLLATE "C",'/',4) COLLATE "C" LIKE :suffix ORDER BY a.id"""),
                {**args, "ids": candidates},
            )
            .mappings()
            .all()
        )
        assets.extend(selected)
        ids = [row["id"] for row in selected]
        if ids:
            # Resolve children only for the accepted Asset window; retain every attribute and outgoing relationship.
            attributes.extend(
                db.execute(
                    text("""SELECT v.asset_id,t.code,coalesce(to_jsonb(v.value_string),to_jsonb(v.value_text),to_jsonb(v.value_integer),to_jsonb(v.value_decimal),to_jsonb(v.value_boolean),to_jsonb(v.value_date),to_jsonb(v.value_datetime),v.value_json) AS value
            FROM asset_attribute_value v JOIN asset_attribute_type t ON t.id=v.attribute_type_id WHERE v.asset_id=ANY(:ids) ORDER BY v.asset_id,t.code,v.position"""),
                    {"ids": ids},
                )
                .mappings()
                .all()
            )
            relationships.extend(
                db.execute(
                    text(
                        """SELECT r.id,r.source_asset_id,r.target_asset_id,r.metadata_json,t.code FROM asset_relationship r JOIN asset_relationship_type t ON t.id=r.relationship_type_id WHERE r.source_asset_id=ANY(:ids) ORDER BY r.id"""
                    ),
                    {"ids": ids},
                )
                .mappings()
                .all()
            )
        cursor = candidates[-1]
    return assets, attributes, relationships

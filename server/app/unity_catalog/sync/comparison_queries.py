"""Indexed, source-local matching over accepted epochs; no inventory-sized Python maps."""

# One bounded keyset of observations joins canonical identities, current name-only generations and proven aliases.
MATCH = r"""
WITH observations AS MATERIALIZED (
 SELECT o.*, p.matched_asset_id parent_asset_id, p.resolved_identity parent_token,
        pa.metadata_json parent_metadata, p.category parent_category, p.facts->>'object_type' parent_kind,
        CASE WHEN o.object_type='column' AND p.resolved_identity IS NOT NULL
          THEN 'uc:column:' || CASE WHEN o.payload #>> '{metadata_json,column_id}' IS NULL THEN 'name:' ELSE 'id:' END ||
           encode(sha256(convert_to(p.resolved_identity,'UTF8') || decode('00','hex') ||
             convert_to(coalesce(o.payload #>> '{metadata_json,column_id}',o.payload->>'name'),'UTF8')),'hex')
          ELSE o.provider_identity END COLLATE "C" token
 FROM source_staged_observation o
 LEFT JOIN LATERAL (SELECT ch.* FROM source_staged_change ch WHERE ch.run_id=o.run_id AND ch.epoch=o.epoch
   AND ch.locator=o.parent_locator AND ch.observation_id IS NOT NULL AND ch.category<>'withheld' ORDER BY ch.id LIMIT 1) p ON true
 LEFT JOIN asset pa ON pa.id=p.matched_asset_id
 WHERE o.run_id=:run AND o.epoch=:epoch AND o.source_id=:source AND o.id>:cursor
   AND o.object_type=ANY(:kinds)
 ORDER BY o.id LIMIT :limit
), lineage_pages AS MATERIALIZED (
 -- Resolve the bounded batch's page candidates once; ordering per object must not backscan retained pages.
 SELECT p.id,p.lineage FROM source_staged_page p
 WHERE p.run_id=:run AND p.epoch=:epoch AND p.lineage ?| ARRAY(
  SELECT locator FROM observations WHERE object_type IN ('table','view'))
), candidates AS (
 SELECT o.*, a.id canonical_id, a.external_id canonical_token, a.status canonical_status,
   a.origin canonical_origin, a.metadata_json canonical_metadata,
   names.number name_count, names.first_id name_id, aliases.ids alias_ids, names.lost_id,
   EXISTS (SELECT 1 FROM source_staged_conflict c WHERE c.run_id=o.run_id AND c.epoch=o.epoch
    AND (c.locator IS NULL OR o.locator=c.locator OR left(o.locator,length(c.locator)+1)=c.locator||'/')) held
 FROM observations o
 LEFT JOIN LATERAL (SELECT a.* FROM asset a
  WHERE a.source_system_id=o.source_id AND a.external_id=o.token COLLATE marketplace_ai_ci LIMIT 1) a ON true
 LEFT JOIN LATERAL (
   SELECT count(*) FILTER (WHERE n.metadata_json #>> '{_source_sync,identity_base}'=o.token) number,
     min(n.id) FILTER (WHERE n.metadata_json #>> '{_source_sync,identity_base}'=o.token) first_id,
     coalesce(bool_or(position(':id:' in (n.external_id COLLATE "C"))>0),false) lost_id
   FROM asset n WHERE n.source_system_id=o.source_id AND n.external_qualified_name COLLATE "C"=o.locator
     AND n.origin='discovered' AND n.status<>'missing'
     AND n.metadata_json #>> '{_source_sync,connector_type}'='unity_catalog'
 ) names ON true
 LEFT JOIN LATERAL (
   SELECT array_agg(l.id ORDER BY l.id) ids
   FROM asset l JOIN asset_type t ON t.id=l.asset_type_id
   WHERE l.source_system_id=o.source_id AND l.origin='discovered'
    AND l.metadata_json #>> '{_source_sync,connector_type}'='unity_catalog'
    AND (position(':name:' in o.token)=0 OR l.status<>'missing')
    AND l.external_id COLLATE "C"=ANY(ARRAY[
      CASE WHEN o.object_type IN ('catalog','schema','table','view') THEN
        o.payload #>> ARRAY['metadata_json',CASE o.object_type WHEN 'catalog' THEN 'catalog_id' WHEN 'schema' THEN 'schema_id' ELSE 'table_id' END] END,
      CASE WHEN position(':name:' in o.token)>0 AND o.object_type<>'column'
        OR o.object_type='column' AND o.payload #>> '{metadata_json,column_id}' IS NULL
        THEN encode(sha256(convert_to(o.locator,'UTF8')),'hex') END,
      CASE WHEN o.object_type='column' AND o.payload #>> '{metadata_json,column_id}' IS NULL
        AND o.parent_metadata #>> '{_source_sync,properties,table_id}' IS NOT NULL
        THEN encode(sha256(convert_to(o.parent_metadata #>> '{_source_sync,properties,table_id}','UTF8') || decode('00','hex') || convert_to(o.payload->>'name','UTF8')),'hex') END
    ] COLLATE "C")
    AND CASE WHEN o.object_type='column' THEN EXISTS (
       SELECT 1 FROM asset_relationship r JOIN asset_relationship_type rt ON rt.id=r.relationship_type_id
       WHERE r.source_asset_id=o.parent_asset_id AND r.target_asset_id=l.id AND rt.code='contains')
      WHEN o.payload #>> ARRAY['metadata_json',CASE o.object_type WHEN 'catalog' THEN 'catalog_id' WHEN 'schema' THEN 'schema_id' ELSE 'table_id' END] IS NOT NULL
       THEN l.metadata_json #> ARRAY['_source_sync','properties',CASE o.object_type WHEN 'catalog' THEN 'catalog_id' WHEN 'schema' THEN 'schema_id' ELSE 'table_id' END]
        =o.payload #> ARRAY['metadata_json',CASE o.object_type WHEN 'catalog' THEN 'catalog_id' WHEN 'schema' THEN 'schema_id' ELSE 'table_id' END]
        AND (t.code COLLATE "C"=o.object_type OR t.code IN ('table','view') AND o.object_type IN ('table','view'))
      ELSE t.code COLLATE "C"=o.object_type AND coalesce(l.metadata_json #> '{_source_sync,properties,catalog_id}','null'::jsonb)='null'::jsonb
       AND coalesce(l.metadata_json #> '{_source_sync,properties,schema_id}','null'::jsonb)='null'::jsonb
       AND coalesce(l.metadata_json #> '{_source_sync,properties,table_id}','null'::jsonb)='null'::jsonb END
 ) aliases ON true
), resolved AS (
 SELECT c.*,
  CASE WHEN held THEN 'selected_scope_conflict'
   WHEN object_type='column' AND (parent_token IS NULL OR parent_category='withheld') THEN 'missing_parent'
   WHEN canonical_id IS NOT NULL AND (canonical_token COLLATE "C"<>token OR canonical_origin<>'discovered'
    OR canonical_metadata #>> '{_source_sync,connector_type}' IS DISTINCT FROM 'unity_catalog') THEN 'canonical_not_owned'
   WHEN canonical_id IS NOT NULL AND (position(':name:' in token)=0 OR canonical_status<>'missing') THEN NULL
   WHEN name_count>1 THEN 'ambiguous_generation'
   WHEN name_count=1 THEN NULL
   WHEN canonical_id IS NOT NULL THEN NULL
   WHEN cardinality(alias_ids)>1 THEN 'ambiguous_legacy'
   WHEN cardinality(alias_ids)=1 THEN NULL
   WHEN position(':name:' in token)>0 AND lost_id THEN 'lost_provider_id'
  END problem,
  CASE WHEN canonical_id IS NOT NULL AND (position(':name:' in token)=0 OR canonical_status<>'missing') THEN canonical_id
   WHEN name_count=1 THEN name_id
   WHEN canonical_id IS NULL AND cardinality(alias_ids)=1 THEN alias_ids[1] END matched_id,
  CASE WHEN name_count=1 AND NOT (canonical_id IS NOT NULL AND (position(':name:' in token)=0 OR canonical_status<>'missing'))
    THEN (SELECT external_id FROM asset WHERE id=name_id)
   WHEN canonical_id IS NOT NULL AND position(':name:' in token)>0 AND canonical_status='missing' AND coalesce(name_count,0)=0
    THEN token||':g:'||:run ELSE token END resolved_token
 FROM candidates c
)
SELECT r.*, to_jsonb(a) target, t.code target_kind, history.fingerprint_version prior_version, history.source_fingerprint prior_fingerprint, coalesce(latest.lineage,r.lineage) collected_lineage
FROM resolved r LEFT JOIN LATERAL (SELECT a.* FROM asset a WHERE a.id=r.matched_id LIMIT 1) a ON true LEFT JOIN asset_type t ON t.id=a.asset_type_id
LEFT JOIN LATERAL (SELECT h.fingerprint_version,h.source_fingerprint FROM source_staged_change h
 JOIN source_staged_discovery d ON d.run_id=h.run_id WHERE h.applied_asset_id=r.matched_id AND d.phase='finished' AND h.run_id<>r.run_id AND h.category<>'withheld' AND h.facts ? 'applied_asset_id'
 ORDER BY h.id DESC LIMIT 1) history ON true
LEFT JOIN LATERAL (SELECT p.lineage->r.locator lineage FROM lineage_pages p
 WHERE r.object_type IN ('table','view') AND p.lineage ? r.locator
 ORDER BY p.id DESC LIMIT 1) latest ON true
ORDER BY r.id
"""

# Missing candidates use accepted complete boundaries, excluding any intersecting conflict and moved namespace identity.
# Reject positively matched targets before evaluating expensive absence authority; every remaining name match stays exact.
MISSING = r"""
WITH selected AS MATERIALIZED (
 -- Choose a bounded source-ID window before probing staging or inspecting metadata/namespace evidence.
 SELECT a.id FROM asset a
 WHERE a.source_system_id=:source AND a.id>:cursor AND a.id<=:window_end
  AND a.origin='discovered' AND a.status IN ('active','deprecated') AND a.scan_eligible
 ORDER BY a.id LIMIT :limit
), candidates AS MATERIALIZED (
 SELECT a.* FROM selected s JOIN asset a ON a.id=s.id
 LEFT JOIN LATERAL (
  -- OFFSET 0 retains a parameterized point probe: planning cannot build the entire matched-ID set instead.
  SELECT true present FROM source_staged_change ch
  WHERE ch.run_id+0=:run AND ch.epoch=:epoch AND ch.matched_asset_id=a.id
   AND ch.observation_id IS NOT NULL AND ch.category<>'withheld'
  LIMIT 1 OFFSET 0
 ) observed ON true
 WHERE observed.present IS NULL AND (a.last_seen_at IS NULL OR a.last_seen_at<:started)
 AND a.created_at<=:started
 AND (:all_catalogs OR split_part(a.external_qualified_name COLLATE "C",'/',4)=ANY(:catalogs))
 AND a.metadata_json #>> '{_source_sync,connector_type}'='unity_catalog'
)
SELECT a.id, to_jsonb(a) target, t.code object_type
FROM candidates a JOIN asset_type t ON t.id=a.asset_type_id
WHERE (:all_schemas OR t.code='catalog' OR split_part(a.external_qualified_name COLLATE "C",'/',5)=ANY(:schemas))
 AND EXISTS (
  SELECT 1 FROM source_staged_population p WHERE p.run_id=:run AND p.epoch=:epoch AND p.status='complete'
  -- Narrow namespace evidence by a fixed-size key; nested storage also needs the exact immediate parent.
  AND (md5(p.locator) IS NULL OR md5(p.locator)=ANY(ARRAY[
    md5(array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:3],'/')),
    md5(array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:4],'/')),
    md5(array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:5],'/')),
    md5(array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:6],'/')),
    CASE WHEN t.code IN ('directory','file') THEN md5(regexp_replace(a.external_qualified_name COLLATE "C",'/[^/]+$','')) END]))
  AND (p.locator IS NULL OR p.locator=ANY(ARRAY[
    array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:3],'/'),
    array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:4],'/'),
    array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:5],'/'),
    array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:6],'/'),
    CASE WHEN t.code IN ('directory','file') THEN regexp_replace(a.external_qualified_name COLLATE "C",'/[^/]+$','') END]))
  AND (p.kinds ? t.code AND (
    p.locator IS NULL AND t.code='catalog'
    OR p.locator IS NOT NULL AND left(a.external_qualified_name COLLATE "C",length(p.locator)+1)=p.locator||'/'
      AND (t.code IN ('table','view','column') OR position('/' in substring((a.external_qualified_name COLLATE "C") from length(p.locator)+2))=0)
  ) OR EXISTS (
    SELECT 1 FROM asset ancestor JOIN asset_type at ON at.id=ancestor.asset_type_id
    WHERE ancestor.source_system_id=a.source_system_id AND at.code IN ('catalog','schema')
     AND ancestor.external_qualified_name COLLATE "C" IN (
       split_part(a.external_qualified_name COLLATE "C",'/',1)||'//'||split_part(a.external_qualified_name COLLATE "C",'/',3)||'/'||split_part(a.external_qualified_name COLLATE "C",'/',4),
       split_part(a.external_qualified_name COLLATE "C",'/',1)||'//'||split_part(a.external_qualified_name COLLATE "C",'/',3)||'/'||split_part(a.external_qualified_name COLLATE "C",'/',4)||'/'||split_part(a.external_qualified_name COLLATE "C",'/',5))
     AND (a.id=ancestor.id OR left(a.external_qualified_name COLLATE "C",length(ancestor.external_qualified_name)+1)=ancestor.external_qualified_name COLLATE "C"||'/')
     AND p.kinds ? at.code
     AND (p.locator IS NULL AND at.code='catalog' OR left(ancestor.external_qualified_name COLLATE "C",length(p.locator)+1)=p.locator||'/' AND position('/' in substring((ancestor.external_qualified_name COLLATE "C") from length(p.locator)+2))=0)
     AND NOT EXISTS (SELECT 1 FROM source_staged_observation o WHERE o.run_id=:run AND o.epoch=:epoch
      AND md5(o.locator)=md5(ancestor.external_qualified_name COLLATE "C")
      AND o.locator=ancestor.external_qualified_name COLLATE "C")
     AND NOT EXISTS (SELECT 1 FROM source_staged_observation o WHERE o.run_id=:run AND o.epoch=:epoch
      AND md5(o.provider_identity)=md5(ancestor.external_id COLLATE "C")
      AND o.provider_identity=ancestor.external_id COLLATE "C")
  ))
  AND NOT EXISTS (SELECT 1 FROM source_staged_conflict c WHERE c.run_id=p.run_id AND c.epoch=p.epoch
    AND (c.locator IS NULL OR p.locator IS NULL OR c.locator=p.locator OR left(c.locator,length(p.locator)+1)=p.locator||'/' OR left(p.locator,length(c.locator)+1)=c.locator||'/'))
 )
ORDER BY a.id LIMIT :limit
"""


MISSING_WINDOW = """
SELECT id FROM asset
WHERE source_system_id=:source AND id>:cursor AND id<=:upper
 AND origin='discovered' AND status IN ('active','deprecated') AND scan_eligible
ORDER BY id LIMIT :limit
"""

MISSING_FRONTIER = """
SELECT id FROM asset WHERE source_system_id=:source
 AND origin='discovered' AND status IN ('active','deprecated') AND scan_eligible
ORDER BY id DESC LIMIT 1
"""

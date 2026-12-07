
WITH unmatched_ids AS MATERIALIZED (
 -- Set subtraction reads each accepted target once, even when a newly staged run is absent from planner statistics.
 SELECT a.id FROM asset a
 WHERE a.source_system_id=:source AND a.id>:cursor AND a.origin='discovered'
  AND a.status IN ('active','deprecated') AND a.scan_eligible
  AND (a.last_seen_at IS NULL OR a.last_seen_at<:started)
 EXCEPT
 SELECT ch.matched_asset_id FROM source_staged_change ch
 WHERE ch.run_id=:run AND ch.epoch=:epoch AND ch.matched_asset_id IS NOT NULL
  AND ch.observation_id IS NOT NULL AND ch.category<>'withheld'
), candidates AS MATERIALIZED (
 -- Expensive provider/namespace evidence is needed only for genuinely unmatched IDs; all authority rules below remain mandatory.
 SELECT a.* FROM unmatched_ids missing JOIN asset a ON a.id=missing.id
 WHERE (:all_catalogs OR split_part(a.external_qualified_name COLLATE "C",'/',4)=ANY(:catalogs))
 AND a.metadata_json #>> '{_source_sync,connector_type}'='unity_catalog'
)
SELECT a.id, to_jsonb(a) target, t.code object_type
FROM candidates a JOIN asset_type t ON t.id=a.asset_type_id
WHERE (:all_schemas OR t.code='catalog' OR split_part(a.external_qualified_name COLLATE "C",'/',5)=ANY(:schemas))
 AND EXISTS (
  SELECT 1 FROM source_staged_population p WHERE p.run_id=:run AND p.epoch=:epoch AND p.status='complete'
  -- Narrow namespace evidence by a fixed-size key; the following exact locator predicate remains authoritative.
  AND (md5(p.locator) IS NULL OR md5(p.locator)=ANY(ARRAY[
    md5(array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:3],'/')),
    md5(array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:4],'/')),
    md5(array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:5],'/')),
    md5(array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:6],'/'))]))
  AND (p.locator IS NULL OR p.locator=ANY(ARRAY[
    array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:3],'/'),
    array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:4],'/'),
    array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:5],'/'),
    array_to_string((string_to_array(a.external_qualified_name COLLATE "C",'/'))[1:6],'/')]))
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

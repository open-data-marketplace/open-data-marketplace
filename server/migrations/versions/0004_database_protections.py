"""Enforce publication, immutable evidence and scan ownership for every writer."""

from migrations.baseline import execute, require_empty_business_data

revision = "pg_0004_database_protections"
down_revision = "pg_0003_relationship_constraints"
branch_labels = None
depends_on = None

# Frozen bodies retain row guards, statement transition tables and readiness invalidation.
FUNCTIONS = (
    (
        "marketplace_asset_history_immutable",
        r"""CREATE OR REPLACE FUNCTION marketplace_asset_history_immutable()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
        DECLARE deleting_source boolean;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                SELECT source.is_deleting INTO deleting_source
                FROM source_system AS source
                JOIN asset ON asset.source_system_id = source.id
                WHERE asset.id = OLD.asset_id
                FOR UPDATE OF source;
                IF deleting_source IS TRUE THEN
                    RETURN OLD;
                END IF;
            END IF;
            RAISE EXCEPTION 'Asset history is immutable outside permanent Source deletion'
                USING ERRCODE = '23514';
        END
        $function$
""",
    ),
    (
        "marketplace_asset_preserve_published_memberships",
        r"""CREATE OR REPLACE FUNCTION marketplace_asset_preserve_published_memberships()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    protected_product INT DEFAULT NULL;
BEGIN
IF NOT EXISTS (SELECT 1 FROM source_system WHERE id=OLD.source_system_id AND is_deleting) THEN
                    BEGIN

            SELECT p.id INTO protected_product FROM data_product p
                JOIN data_product_asset m ON m.data_product_id=p.id
                WHERE m.asset_id=OLD.id AND (p.current_published_version IS NOT NULL OR EXISTS (
                    SELECT 1 FROM data_product_release r WHERE r.data_product_id=p.id
                )) LIMIT 1 FOR SHARE;
            IF protected_product IS NOT NULL THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'published_product_asset_removal_forbidden: archive the Asset to preserve published dependencies';
            END IF;
        END;
                END IF;
    RETURN OLD;
END
$function$
""",
    ),
    (
        "marketplace_business_context_property_guard",
        r"""CREATE OR REPLACE FUNCTION marketplace_business_context_property_guard()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
        BEGIN
            IF EXISTS (SELECT 1 FROM business_term_revision WHERE id=NEW.revision_id AND is_context_only) THEN
                RAISE EXCEPTION 'Local review packages cannot own semantic properties' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END
        $function$
""",
    ),
    (
        "marketplace_business_context_revision_guard",
        r"""CREATE OR REPLACE FUNCTION marketplace_business_context_revision_guard()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
        DECLARE imported boolean;
        BEGIN
            SELECT referenced_business_concept_id IS NOT NULL INTO imported
            FROM business_term WHERE id=NEW.business_term_id;
            IF NEW.is_context_only IS DISTINCT FROM imported THEN
                RAISE EXCEPTION 'Imported concepts require context-only review revisions' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END
        $function$
""",
    ),
    (
        "marketplace_business_reference_guard",
        r"""CREATE OR REPLACE FUNCTION marketplace_business_reference_guard()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
        DECLARE authoritative business_term;
        BEGIN
            IF TG_OP='DELETE' THEN
                IF OLD.referenced_business_concept_id IS NOT NULL
                   AND EXISTS (SELECT 1 FROM business_term WHERE parent_id=OLD.id) THEN
                    RAISE EXCEPTION 'Business reference is used by a local hierarchy' USING ERRCODE='23514';
                END IF;
                RETURN OLD;
            END IF;
            IF TG_OP = 'UPDATE' THEN
                IF OLD.referenced_business_concept_id IS DISTINCT FROM NEW.referenced_business_concept_id THEN
                    RAISE EXCEPTION 'Business reference identity cannot change' USING ERRCODE='23514';
                END IF;
                IF (OLD.kind IS DISTINCT FROM NEW.kind OR OLD.glossary_id IS DISTINCT FROM NEW.glossary_id)
                   AND EXISTS (SELECT 1 FROM business_term WHERE referenced_business_concept_id=OLD.id) THEN
                    RAISE EXCEPTION 'An imported authoritative concept cannot change kind or Collection' USING ERRCODE='23514';
                END IF;
            END IF;
            IF NEW.referenced_business_concept_id IS NOT NULL THEN
                SELECT * INTO authoritative FROM business_term
                WHERE id=NEW.referenced_business_concept_id FOR SHARE;
                IF NOT FOUND OR authoritative.referenced_business_concept_id IS NOT NULL
                   OR authoritative.kind <> NEW.kind OR authoritative.glossary_id=NEW.glossary_id THEN
                    RAISE EXCEPTION 'Reference requires a same-kind authoritative concept in another Collection' USING ERRCODE='23514';
                END IF;
                IF TG_OP='INSERT' AND authoritative.archived THEN
                    RAISE EXCEPTION 'Archived concepts cannot be imported' USING ERRCODE='23514';
                END IF;
                IF TG_OP='UPDATE' AND (NEW.kind IS DISTINCT FROM OLD.kind OR NEW.glossary_id IS DISTINCT FROM OLD.glossary_id) THEN
                    RAISE EXCEPTION 'Business reference kind and Collection cannot change' USING ERRCODE='23514';
                END IF;
            END IF;
            RETURN NEW;
        END
        $function$
""",
    ),
    (
        "marketplace_close_unity_readiness",
        r"""CREATE OR REPLACE FUNCTION marketplace_close_unity_readiness()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
    BEGIN
      UPDATE source_staged_finalization_receipt SET payload=jsonb_set(payload,'{active}','false'::jsonb),updated_at=CURRENT_TIMESTAMP
      WHERE run_id=NEW.id AND stage='readiness_guard' AND payload->>'active'='true';
      RETURN NEW;
    END $function$
""",
    ),
    (
        "marketplace_container_asset_source_insert",
        r"""CREATE OR REPLACE FUNCTION marketplace_container_asset_source_insert()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NEW.imported_asset_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM asset WHERE id=NEW.imported_asset_id AND source_system_id=NEW.source_system_id) THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Container Asset must belong to the same source'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_container_asset_source_update",
        r"""CREATE OR REPLACE FUNCTION marketplace_container_asset_source_update()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NEW.imported_asset_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM asset WHERE id=NEW.imported_asset_id AND source_system_id=NEW.source_system_id) THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Container Asset must belong to the same source'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_external_client_kind_immutable",
        r"""CREATE OR REPLACE FUNCTION marketplace_external_client_kind_immutable()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NEW.client_type <> OLD.client_type THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'External client type is immutable';
        END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_filter_group_active_policy_insert",
        r"""CREATE OR REPLACE FUNCTION marketplace_filter_group_active_policy_insert()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NEW.active_policy_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM source_filter_group_policy WHERE id=NEW.active_policy_id AND group_id=NEW.id AND source_system_id=NEW.source_system_id AND status='published') THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Filter Groups require a published same-group policy'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_filter_group_active_policy_update",
        r"""CREATE OR REPLACE FUNCTION marketplace_filter_group_active_policy_update()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NEW.active_policy_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM source_filter_group_policy WHERE id=NEW.active_policy_id AND group_id=NEW.id AND source_system_id=NEW.source_system_id AND status='published') THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Filter Groups require a published same-group policy'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_filter_group_policy_immutable_delete",
        r"""CREATE OR REPLACE FUNCTION marketplace_filter_group_policy_immutable_delete()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NOT EXISTS (SELECT 1 FROM source_system WHERE id=OLD.source_system_id AND is_deleting) THEN
                    BEGIN IF OLD.status='published' THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Published group policies are immutable'; END IF; END;
                END IF;
    RETURN OLD;
END
$function$
""",
    ),
    (
        "marketplace_filter_group_policy_immutable_update",
        r"""CREATE OR REPLACE FUNCTION marketplace_filter_group_policy_immutable_update()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF OLD.status='published' THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Published group policies are immutable'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_guard_unity_claims",
        r"""CREATE OR REPLACE FUNCTION marketplace_guard_unity_claims()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
    DECLARE target_run integer; frozen jsonb; current_phase text; targets integer[];
    BEGIN
      IF TG_OP='INSERT' THEN SELECT array_agg(DISTINCT run_id ORDER BY run_id) INTO targets FROM new_claims;
      ELSIF TG_OP='DELETE' THEN SELECT array_agg(DISTINCT run_id ORDER BY run_id) INTO targets FROM old_claims;
      ELSE SELECT array_agg(run_id ORDER BY run_id) INTO targets FROM (SELECT run_id FROM old_claims UNION SELECT run_id FROM new_claims) runs;
      END IF;
      FOREACH target_run IN ARRAY coalesce(targets,ARRAY[]::integer[]) LOOP
        SELECT comparison,phase INTO frozen,current_phase FROM source_staged_discovery WHERE run_id=target_run FOR SHARE;
        IF frozen->'completion'->>'done'='true' THEN
          IF TG_OP='INSERT' OR TG_OP='DELETE' AND current_phase NOT IN ('finished','abandoned') THEN
            RAISE EXCEPTION 'Unity comparison membership is frozen' USING ERRCODE='23514';
          END IF;
          IF TG_OP='UPDATE' THEN
            IF EXISTS(SELECT 1 FROM old_claims o FULL JOIN new_claims n USING(id)
              WHERE coalesce(o.run_id,n.run_id)=target_run AND ROW(o.run_id,o.epoch,o.key,o.observation_id,o.matched_asset_id,o.resolved_identity,o.locator,o.category,o.reason,o.fingerprint_version,o.source_fingerprint,o.target_state,o.facts->'selected_scope_held')
              IS DISTINCT FROM ROW(n.run_id,n.epoch,n.key,n.observation_id,n.matched_asset_id,n.resolved_identity,n.locator,n.category,n.reason,n.fingerprint_version,n.source_fingerprint,n.target_state,n.facts->'selected_scope_held')) THEN
              RAISE EXCEPTION 'Unity comparison assertion is frozen' USING ERRCODE='23514';
            END IF;
            IF EXISTS(SELECT 1 FROM old_claims o JOIN new_claims n USING(id) WHERE n.run_id=target_run
                AND ROW(o.applied_asset_id,o.verified,o.application_before,o.application_after,o.facts) IS DISTINCT FROM ROW(n.applied_asset_id,n.verified,n.application_before,n.application_after,n.facts)) THEN
              UPDATE source_staged_finalization_receipt g SET payload=jsonb_set(g.payload,'{revision}',to_jsonb(coalesce((g.payload->>'revision')::bigint,0)+1)),updated_at=CURRENT_TIMESTAMP
              FROM source_system_sync_run r WHERE g.run_id=target_run AND r.id=g.run_id AND r.status IN ('queued','running')
                AND g.stage='readiness_guard' AND g.key='applied-v1' AND g.payload->>'active'='true';
            END IF;
          END IF;
        END IF;
      END LOOP;
      RETURN NULL;
    END $function$
""",
    ),
    (
        "marketplace_guard_unity_frozen_input",
        r"""CREATE OR REPLACE FUNCTION marketplace_guard_unity_frozen_input()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
    DECLARE target_run integer; frozen jsonb; current_phase text; targets integer[];
    BEGIN
      IF TG_OP='INSERT' THEN
        SELECT array_agg(DISTINCT run_id ORDER BY run_id) INTO targets FROM new_input;
      ELSIF TG_OP='DELETE' THEN
        SELECT array_agg(DISTINCT run_id ORDER BY run_id) INTO targets FROM old_input;
      ELSE
        SELECT array_agg(run_id ORDER BY run_id) INTO targets FROM
          (SELECT run_id FROM old_input UNION SELECT run_id FROM new_input) runs;
      END IF;
      FOREACH target_run IN ARRAY coalesce(targets,ARRAY[]::integer[]) LOOP
        SELECT validation,phase INTO frozen,current_phase FROM source_staged_discovery WHERE run_id=target_run FOR SHARE;
        IF frozen IS NOT NULL AND frozen<>'{}'::jsonb THEN
          IF TG_OP<>'DELETE' OR current_phase NOT IN ('finished','abandoned') THEN
            RAISE EXCEPTION 'Unity validation input is frozen' USING ERRCODE='23514';
          END IF;
        END IF;
      END LOOP;
      RETURN NULL;
    END $function$
""",
    ),
    (
        "marketplace_invalidate_unity_targets",
        r"""CREATE OR REPLACE FUNCTION marketplace_invalidate_unity_targets()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
    BEGIN
      IF TG_OP='DELETE' THEN
        WITH affected AS MATERIALIZED (
          SELECT c.run_id,c.epoch,'applied-v1'::text guard_key FROM old_assets a JOIN source_staged_change c ON c.applied_asset_id=a.id
          UNION SELECT c.run_id,c.epoch,'missing-v1'::text FROM old_assets a JOIN source_staged_change c ON c.matched_asset_id=a.id AND c.category='potentially_missing'
        )
        UPDATE source_staged_finalization_receipt g SET payload=jsonb_set(g.payload,'{revision}',to_jsonb(coalesce((g.payload->>'revision')::bigint,0)+1)),updated_at=CURRENT_TIMESTAMP
        FROM affected a,source_system_sync_run r WHERE g.run_id=a.run_id AND g.epoch=a.epoch AND g.key=a.guard_key AND g.stage='readiness_guard'
          AND r.id=g.run_id AND r.status IN ('queued','running') AND g.payload->>'active'='true';
      ELSE
        WITH changed AS MATERIALIZED (
          SELECT n.id,ROW(n.source_system_id,n.external_id COLLATE "C",n.external_qualified_name COLLATE "C",n.asset_type_id) IS DISTINCT FROM ROW(o.source_system_id,o.external_id COLLATE "C",o.external_qualified_name COLLATE "C",o.asset_type_id) identity_changed,
            ROW(n.status,n.scan_eligible) IS DISTINCT FROM ROW(o.status,o.scan_eligible) lifecycle_changed FROM old_assets o JOIN new_assets n USING(id)
        ),affected AS MATERIALIZED (
          SELECT c.run_id,c.epoch,'applied-v1'::text guard_key FROM changed a JOIN source_staged_change c ON c.applied_asset_id=a.id WHERE a.identity_changed
          UNION SELECT c.run_id,c.epoch,'missing-v1'::text FROM changed a JOIN source_staged_change c ON c.matched_asset_id=a.id AND c.category='potentially_missing' WHERE a.identity_changed OR a.lifecycle_changed
        )
        UPDATE source_staged_finalization_receipt g SET payload=jsonb_set(g.payload,'{revision}',to_jsonb(coalesce((g.payload->>'revision')::bigint,0)+1)),updated_at=CURRENT_TIMESTAMP
        FROM affected a,source_system_sync_run r WHERE g.run_id=a.run_id AND g.epoch=a.epoch AND g.key=a.guard_key AND g.stage='readiness_guard'
          AND r.id=g.run_id AND r.status IN ('queued','running') AND g.payload->>'active'='true';
      END IF;
      RETURN NULL;
    END $function$
""",
    ),
    (
        "marketplace_lineage_snapshot_immutable",
        r"""CREATE OR REPLACE FUNCTION marketplace_lineage_snapshot_immutable()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NOT (OLD.lineage_snapshot IS NOT DISTINCT FROM NEW.lineage_snapshot) THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Queued lineage inputs are immutable'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_mapping_snapshot_immutable",
        r"""CREATE OR REPLACE FUNCTION marketplace_mapping_snapshot_immutable()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NOT (OLD.mapping_snapshot IS NOT DISTINCT FROM NEW.mapping_snapshot) THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Queued delegation snapshots are immutable'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_product_asset_claim",
        r"""CREATE OR REPLACE FUNCTION marketplace_product_asset_claim()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    family INT;
    claimed INT;
BEGIN
SELECT family_id INTO family FROM data_product WHERE id=NEW.data_product_id;
            SELECT product_family_id INTO claimed FROM asset WHERE id=NEW.asset_id FOR UPDATE;
            IF claimed IS NOT NULL AND claimed <> family THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Asset belongs to another Product family';
            END IF;
            UPDATE asset SET product_family_id=family WHERE id=NEW.asset_id;
            NEW.family_id := family;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_product_asset_identity",
        r"""CREATE OR REPLACE FUNCTION marketplace_product_asset_identity()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NEW.asset_id <> OLD.asset_id OR NEW.data_product_id <> OLD.data_product_id OR NEW.family_id <> OLD.family_id THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Unlink and relink instead of retargeting membership';
            END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_product_asset_release",
        r"""CREATE OR REPLACE FUNCTION marketplace_product_asset_release()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    claimed INT;
BEGIN
SELECT product_family_id INTO claimed FROM asset WHERE id=OLD.asset_id FOR UPDATE;
            UPDATE asset SET product_family_id=NULL WHERE id=OLD.asset_id
                AND NOT EXISTS (SELECT 1 FROM data_product_asset WHERE asset_id=OLD.asset_id);
    RETURN OLD;
END
$function$
""",
    ),
    (
        "marketplace_product_family_no_update",
        r"""CREATE OR REPLACE FUNCTION marketplace_product_family_no_update()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF (NEW.public_id COLLATE "C") <> (OLD.public_id COLLATE "C") THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Product family identity is immutable';
            END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_product_major_identity",
        r"""CREATE OR REPLACE FUNCTION marketplace_product_major_identity()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    family INT;
    predecessor_major INT;
    predecessor_family INT;
    predecessor_environment VARCHAR(64);
BEGIN
SELECT id INTO family FROM data_product_family WHERE id=NEW.family_id FOR UPDATE;
            IF NOT (NEW.environment COLLATE "C") ~ '^[a-z][a-z0-9_-]{0,63}$' THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Product environment must be a canonical identifier';
            END IF;
            IF NEW.major_version=1 THEN
                IF NEW.predecessor_id IS NOT NULL THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'First major has no predecessor';
                END IF;
            ELSE
                SELECT major_version, family_id, environment
                    INTO predecessor_major, predecessor_family, predecessor_environment
                    FROM data_product WHERE id=NEW.predecessor_id;
                IF predecessor_major IS NULL OR predecessor_major+1 <> NEW.major_version
                    OR predecessor_family <> NEW.family_id
                    OR (predecessor_environment COLLATE "C") <> (NEW.environment COLLATE "C") THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Major requires immediate same-family/environment predecessor';
                END IF;
            END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_product_preserve_identity",
        r"""CREATE OR REPLACE FUNCTION marketplace_product_preserve_identity()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    previous_release INT;
    next_release INT;
BEGIN
IF NEW.family_id <> OLD.family_id OR NEW.major_version <> OLD.major_version
                OR NOT (NEW.predecessor_id IS NOT DISTINCT FROM OLD.predecessor_id)
                OR NEW.publication_method <> OLD.publication_method
                OR NEW.creation_method_known <> OLD.creation_method_known
                OR (NEW.environment COLLATE "C") <> (OLD.environment COLLATE "C") THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Product family, environment, major, predecessor and creation evidence are immutable';
            END IF;
            IF NEW.legacy_baseline <> OLD.legacy_baseline
                AND (NEW.legacy_baseline OR NEW.current_published_version IS NULL) THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Legacy baseline requires explicit release adoption';
            END IF;
            IF NEW.publication_method='programmatic' AND NEW.status='published' AND NEW.current_published_version IS NULL THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Programmatic publication requires an immutable release';
            END IF;
            IF OLD.current_published_version IS NOT NULL AND NOT (NEW.current_published_version IS NOT DISTINCT FROM OLD.current_published_version) THEN
                SELECT id INTO previous_release FROM data_product_release WHERE data_product_id=OLD.id AND version=OLD.current_published_version;
                SELECT id INTO next_release FROM data_product_release WHERE data_product_id=OLD.id AND version=NEW.current_published_version;
                IF next_release IS NULL OR next_release <= previous_release THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Current release cannot be removed or moved backwards';
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM data_product_release
                    WHERE id=next_release AND predecessor_release_id=previous_release
                ) THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Current release must advance its immutable predecessor';
                END IF;
                IF NEW.domain_id <> OLD.domain_id OR NEW.type <> OLD.type THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Release progression cannot change domain or architecture';
                END IF;
            END IF;
            IF OLD.current_published_version IS NOT NULL
                AND (NEW.current_published_version IS NOT DISTINCT FROM OLD.current_published_version)
                AND ((NEW.name COLLATE "C") <> (OLD.name COLLATE "C") OR (NEW.definition COLLATE "C") <> (OLD.definition COLLATE "C")
                    OR NEW.type <> OLD.type OR NEW.update_frequency <> OLD.update_frequency
                    OR NEW.domain_id <> OLD.domain_id OR NEW.data_product_owner_id <> OLD.data_product_owner_id) THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Versioned Product metadata requires a new release';
            END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_product_preserve_published_memberships",
        r"""CREATE OR REPLACE FUNCTION marketplace_product_preserve_published_memberships()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF OLD.current_published_version IS NOT NULL OR EXISTS (
                SELECT 1 FROM data_product_release r WHERE r.data_product_id=OLD.id
            ) THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'published_product_asset_removal_forbidden: retire the Product to preserve published dependencies';
            END IF;
    RETURN OLD;
END
$function$
""",
    ),
    (
        "marketplace_product_publication_asset_delete",
        r"""CREATE OR REPLACE FUNCTION marketplace_product_publication_asset_delete()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    protected BOOLEAN DEFAULT FALSE;
BEGIN
IF NOT EXISTS (SELECT 1 FROM source_system WHERE id=(SELECT source_system_id FROM asset WHERE id=OLD.asset_id) AND is_deleting) THEN
                    BEGIN

            SELECT (p.current_published_version IS NOT NULL OR EXISTS (
                SELECT 1 FROM data_product_release r WHERE r.data_product_id=p.id
            )) INTO protected FROM data_product p WHERE p.id=OLD.data_product_id FOR SHARE;
            IF protected THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'published_product_asset_removal_forbidden: published Product memberships must be retained';
            END IF;
        END;
                END IF;
    RETURN OLD;
END
$function$
""",
    ),
    (
        "marketplace_product_publication_asset_insert",
        r"""CREATE OR REPLACE FUNCTION marketplace_product_publication_asset_insert()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    current_version VARCHAR(64) DEFAULT NULL;
    outputs jsonb;
BEGIN
SELECT p.current_published_version,jsonb_path_query_array(r.schema_snapshot,'$.elements.*.asset_id')
                    INTO current_version,outputs FROM data_product p
                    LEFT JOIN data_product_release r ON r.data_product_id=p.id
                        AND r.version=p.current_published_version
                    WHERE p.id=NEW.data_product_id FOR SHARE OF p;
                IF current_version IS NOT NULL
                    AND NOT COALESCE(outputs @> to_jsonb(NEW.asset_id),false) THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PUBLICATION_REQUIRED: output membership requires a matching immutable release';
                END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_product_publication_insert",
        r"""CREATE OR REPLACE FUNCTION marketplace_product_publication_insert()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NEW.status='published' THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PUBLICATION_REQUIRED: create an unpublished Product before storing its release';
            END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_product_publication_update",
        r"""CREATE FUNCTION marketplace_product_publication_update() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    validated_release INT DEFAULT NULL;
BEGIN
IF (OLD.status='published' AND NEW.status NOT IN ('published','contained','retired'))
                OR (OLD.status='contained' AND NEW.status NOT IN ('contained','retired'))
                OR (OLD.status='retired' AND NEW.status <> 'retired')
                OR (NEW.status IN ('ideation','design','build') AND (
                    OLD.current_published_version IS NOT NULL
                    OR EXISTS (SELECT 1 FROM data_product_release WHERE data_product_id=OLD.id)
                )) THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PRODUCT_STATUS_TRANSITION: published history and forward lifecycle are irreversible';
            END IF;
            IF NEW.status='published' THEN
                SELECT id INTO validated_release FROM data_product_release
                    WHERE data_product_id=NEW.id AND version=NEW.current_published_version
                        AND (validation_report #> '{valid}')='true'::jsonb
                        AND (declaration #>> '{apiVersion}') COLLATE "C"='v1.1.0'
                        AND (declaration #>> '{kind}') COLLATE "C"='DataProduct'
                        AND schema_sha256='b7eae1af15b3c6b18e5dffaa2119212acb38ec73286933c76d16c8712e0d90d1'
                        AND profile_version='marketplace-publishing-v1'
                        AND (resolved_references #> '{owner,id}')=to_jsonb(NEW.data_product_owner_id)
                        AND marketplace_json_length(resolved_references #> '{outputs}')>0
                        AND marketplace_json_length(schema_snapshot #> '{elements}')>0
                    FOR SHARE;
                IF validated_release IS NULL THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'PUBLICATION_REQUIRED: Published requires a validated current immutable release';
                END IF;
            END IF;
    RETURN NEW;
END
$$""",
    ),
    (
        "marketplace_product_release_actor_kind",
        r"""CREATE OR REPLACE FUNCTION marketplace_product_release_actor_kind()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NEW.actor_application_id IS NOT NULL AND (NEW.channel='steward_ui' OR NOT EXISTS
            (SELECT 1 FROM external_agent WHERE id=NEW.actor_application_id AND client_type='external_application')) THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Publication requires an application actor and programmatic channel';
        END IF;
        IF NEW.actor_agent_id IS NOT NULL AND NOT EXISTS
            (SELECT 1 FROM external_agent WHERE id=NEW.actor_agent_id AND client_type='external_agent') THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Agent publication requires an agent identity';
        END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_product_release_identity",
        r"""CREATE OR REPLACE FUNCTION marketplace_product_release_identity()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    product_major INT;
    product_family INT;
    product_environment VARCHAR(64);
    current_version VARCHAR(64);
    predecessor_product INT;
    expected_predecessor INT DEFAULT NULL;
    previous_version VARCHAR(64);
    release_major numeric;
    release_minor numeric;
    release_patch numeric;
    previous_minor numeric;
    previous_patch numeric;
BEGIN
SELECT major_version,family_id,environment,current_published_version,predecessor_id
                INTO product_major,product_family,product_environment,current_version,predecessor_product
                FROM data_product WHERE id=NEW.data_product_id FOR UPDATE;
            IF product_major IS NULL OR product_family <> NEW.family_id
                OR (product_environment COLLATE "C") <> (NEW.environment COLLATE "C") THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Release must match its Product family and environment';
            END IF;
            IF NOT (NEW.version COLLATE "C") ~ '^[1-9][0-9]*[.](0|[1-9][0-9]*)[.](0|[1-9][0-9]*)$' THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Release requires a canonical semantic version';
            END IF;
            release_major := split_part(NEW.version COLLATE "C",'.',1)::numeric;
            release_minor := split_part(NEW.version COLLATE "C",'.',2)::numeric;
            release_patch := split_part(NEW.version COLLATE "C",'.',3)::numeric;
            IF release_major <> product_major OR release_minor > 2147483647 OR release_patch > 2147483647 THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Release version must match the Product major and supported range';
            END IF;
            IF current_version IS NOT NULL THEN
                SELECT id,version INTO expected_predecessor,previous_version
                    FROM data_product_release WHERE data_product_id=NEW.data_product_id AND version=current_version FOR SHARE;
                previous_minor := split_part(previous_version COLLATE "C",'.',2)::numeric;
                previous_patch := split_part(previous_version COLLATE "C",'.',3)::numeric;
                IF NOT (
                    (release_minor=previous_minor AND release_patch=previous_patch+1)
                    OR (release_minor=previous_minor+1 AND release_patch=0)
                ) THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Release must advance one patch or one minor';
                END IF;
            ELSE
                IF release_minor <> 0 OR release_patch <> 0 THEN
                    RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Initial major release starts at major.0.0';
                END IF;
                IF predecessor_product IS NOT NULL THEN
                    SELECT r.id INTO expected_predecessor FROM data_product p
                        JOIN data_product_release r ON r.data_product_id=p.id AND r.version=p.current_published_version
                        WHERE p.id=predecessor_product FOR SHARE;
                    IF expected_predecessor IS NULL THEN
                        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'New major requires a published predecessor release';
                    END IF;
                END IF;
            END IF;
            IF NOT (NEW.predecessor_release_id IS NOT DISTINCT FROM expected_predecessor) THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Release requires its current same-environment predecessor';
            END IF;
            IF (NEW.declaration_source='submitted_yaml') <> (NEW.original_submitted_yaml IS NOT NULL)
                OR (NEW.declaration_source='generated_ui') <> (NEW.channel='steward_ui')
                OR (NEW.channel='steward_ui' AND NEW.actor_agent_id IS NOT NULL) THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Release declaration origin must match its trusted channel';
            END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_product_release_no_delete",
        r"""CREATE OR REPLACE FUNCTION marketplace_product_release_no_delete()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Product releases are immutable';
    RETURN OLD;
END
$function$
""",
    ),
    (
        "marketplace_product_release_no_update",
        r"""CREATE OR REPLACE FUNCTION marketplace_product_release_no_update()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Product releases are immutable';
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_scan_policy_immutable_delete",
        r"""CREATE OR REPLACE FUNCTION marketplace_scan_policy_immutable_delete()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
-- PostgreSQL fires child guards during source cascades; MySQL did not.
IF pg_trigger_depth() > 1 AND NOT EXISTS (
    SELECT 1 FROM source_system WHERE id=OLD.source_system_id
) THEN
    RETURN OLD;
END IF;
IF NOT EXISTS (SELECT 1 FROM source_system WHERE id=OLD.source_system_id AND is_deleting) THEN
                    BEGIN IF OLD.status='published' THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Published scan policies are immutable'; END IF; END;
                END IF;
    RETURN OLD;
END
$function$
""",
    ),
    (
        "marketplace_scan_policy_immutable_update",
        r"""CREATE OR REPLACE FUNCTION marketplace_scan_policy_immutable_update()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF OLD.status='published' THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Published scan policies are immutable'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_scope_reservation_no_delete",
        r"""CREATE OR REPLACE FUNCTION marketplace_scope_reservation_no_delete()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NOT EXISTS (SELECT 1 FROM source_system WHERE id=OLD.source_system_id AND is_deleting) THEN
                    BEGIN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Revoke or explicitly reassign scope reservations; deletion is forbidden'; END;
                END IF;
    RETURN OLD;
END
$function$
""",
    ),
    (
        "marketplace_source_active_policy_insert",
        r"""CREATE OR REPLACE FUNCTION marketplace_source_active_policy_insert()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NEW.active_scan_policy_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM source_scan_policy WHERE id=NEW.active_scan_policy_id AND status='published') THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Scan references require a published policy'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_source_active_policy_update",
        r"""CREATE OR REPLACE FUNCTION marketplace_source_active_policy_update()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NEW.active_scan_policy_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM source_scan_policy WHERE id=NEW.active_scan_policy_id AND status='published') THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Scan references require a published policy'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_source_scan_domain_rule_delete",
        r"""CREATE OR REPLACE FUNCTION marketplace_source_scan_domain_rule_delete()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NOT EXISTS (SELECT 1 FROM source_system WHERE id=OLD.source_system_id AND is_deleting) THEN
                    BEGIN IF (SELECT status FROM source_scan_policy WHERE id=OLD.policy_id)='published' THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Published scan rules are immutable'; END IF; END;
                END IF;
    RETURN OLD;
END
$function$
""",
    ),
    (
        "marketplace_source_scan_domain_rule_insert",
        r"""CREATE OR REPLACE FUNCTION marketplace_source_scan_domain_rule_insert()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF (SELECT status FROM source_scan_policy WHERE id=NEW.policy_id)='published' THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Published scan rules are immutable'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_source_scan_domain_rule_update",
        r"""CREATE OR REPLACE FUNCTION marketplace_source_scan_domain_rule_update()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF (SELECT status FROM source_scan_policy WHERE id=OLD.policy_id)='published' OR (SELECT status FROM source_scan_policy WHERE id=NEW.policy_id)='published' THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Published scan rules are immutable'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_source_scan_scope_rule_delete",
        r"""CREATE OR REPLACE FUNCTION marketplace_source_scan_scope_rule_delete()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NOT EXISTS (SELECT 1 FROM source_system WHERE id=OLD.source_system_id AND is_deleting) THEN
                    BEGIN IF (SELECT status FROM source_scan_policy WHERE id=OLD.policy_id)='published' THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Published scan rules are immutable'; END IF; END;
                END IF;
    RETURN OLD;
END
$function$
""",
    ),
    (
        "marketplace_source_scan_scope_rule_insert",
        r"""CREATE OR REPLACE FUNCTION marketplace_source_scan_scope_rule_insert()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF (SELECT status FROM source_scan_policy WHERE id=NEW.policy_id)='published' THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Published scan rules are immutable'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_source_scan_scope_rule_update",
        r"""CREATE OR REPLACE FUNCTION marketplace_source_scan_scope_rule_update()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF (SELECT status FROM source_scan_policy WHERE id=OLD.policy_id)='published' OR (SELECT status FROM source_scan_policy WHERE id=NEW.policy_id)='published' THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Published scan rules are immutable'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_sync_published_policy_insert",
        r"""CREATE OR REPLACE FUNCTION marketplace_sync_published_policy_insert()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NEW.scan_policy_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM source_scan_policy WHERE id=NEW.scan_policy_id AND status='published') THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Scan references require a published policy'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_sync_published_policy_update",
        r"""CREATE OR REPLACE FUNCTION marketplace_sync_published_policy_update()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NEW.scan_policy_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM source_scan_policy WHERE id=NEW.scan_policy_id AND status='published') THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Scan references require a published policy'; END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_trg_duc_requester_identity",
        r"""CREATE OR REPLACE FUNCTION marketplace_trg_duc_requester_identity()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF (NOT (OLD.requested_by_user_id IS NOT DISTINCT FROM NEW.requested_by_user_id)
            OR NOT (OLD.requested_by_agent_id IS NOT DISTINCT FROM NEW.requested_by_agent_id))
            AND EXISTS(SELECT 1 FROM data_use_contract_revision WHERE data_use_contract_id=OLD.id)
        THEN RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Revision requester identity is permanent';
        END IF;
    RETURN NEW;
END
$function$
""",
    ),
    (
        "marketplace_trg_duc_revision_delete_guard",
        r"""CREATE OR REPLACE FUNCTION marketplace_trg_duc_revision_delete_guard()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
IF NOT EXISTS (
                SELECT 1 FROM data_use_contract
                WHERE id = OLD.data_use_contract_id AND deletion_pending
            ) THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Data Use Contract revisions are immutable';
            END IF;
    RETURN OLD;
END
$function$
""",
    ),
    (
        "marketplace_trg_duc_revision_no_update",
        r"""CREATE OR REPLACE FUNCTION marketplace_trg_duc_revision_no_update()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
BEGIN
RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'Data Use Contract revisions are immutable';
    RETURN NEW;
END
$function$
""",
    ),
    (
        "protect_scan_performance_settings",
        r"""CREATE OR REPLACE FUNCTION protect_scan_performance_settings()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
    BEGIN
      IF OLD.performance_settings IS NOT NULL AND NEW.performance_settings IS DISTINCT FROM OLD.performance_settings THEN
        RAISE EXCEPTION 'Scan performance settings are immutable';
      END IF;
      RETURN NEW;
    END $function$
""",
    ),
)

TRIGGERS = (
    (
        "asset_history",
        "asset_history_immutable",
        r"""CREATE TRIGGER asset_history_immutable BEFORE DELETE OR UPDATE ON asset_history FOR EACH ROW EXECUTE FUNCTION marketplace_asset_history_immutable()""",
    ),
    (
        "business_term_revision_property",
        "business_context_property_guard",
        r"""CREATE TRIGGER business_context_property_guard BEFORE INSERT OR UPDATE ON business_term_revision_property FOR EACH ROW EXECUTE FUNCTION marketplace_business_context_property_guard()""",
    ),
    (
        "business_term_revision",
        "business_context_revision_guard",
        r"""CREATE TRIGGER business_context_revision_guard BEFORE INSERT OR UPDATE ON business_term_revision FOR EACH ROW EXECUTE FUNCTION marketplace_business_context_revision_guard()""",
    ),
    (
        "business_term",
        "business_reference_guard",
        r"""CREATE TRIGGER business_reference_guard BEFORE INSERT OR DELETE OR UPDATE ON business_term FOR EACH ROW EXECUTE FUNCTION marketplace_business_reference_guard()""",
    ),
    (
        "source_system_sync_run",
        "close_unity_readiness",
        r"""CREATE TRIGGER close_unity_readiness AFTER UPDATE OF status ON source_system_sync_run FOR EACH ROW WHEN (((old.status IS DISTINCT FROM new.status) AND (new.status <> ALL (ARRAY['queued'::source_system_sync_status, 'running'::source_system_sync_status])))) EXECUTE FUNCTION marketplace_close_unity_readiness()""",
    ),
    (
        "asset",
        "guard_000_asset_preserve_published_memberships",
        r"""CREATE TRIGGER guard_000_asset_preserve_published_memberships BEFORE DELETE ON asset FOR EACH ROW EXECUTE FUNCTION marketplace_asset_preserve_published_memberships()""",
    ),
    (
        "data_product",
        "guard_001_product_major_identity",
        r"""CREATE TRIGGER guard_001_product_major_identity BEFORE INSERT ON data_product FOR EACH ROW EXECUTE FUNCTION marketplace_product_major_identity()""",
    ),
    (
        "data_product",
        "guard_002_product_publication_insert",
        r"""CREATE TRIGGER guard_002_product_publication_insert BEFORE INSERT ON data_product FOR EACH ROW EXECUTE FUNCTION marketplace_product_publication_insert()""",
    ),
    (
        "data_product",
        "guard_003_product_publication_update",
        r"""CREATE TRIGGER guard_003_product_publication_update BEFORE UPDATE ON data_product FOR EACH ROW EXECUTE FUNCTION marketplace_product_publication_update()""",
    ),
    (
        "data_product",
        "guard_004_product_preserve_identity",
        r"""CREATE TRIGGER guard_004_product_preserve_identity BEFORE UPDATE ON data_product FOR EACH ROW EXECUTE FUNCTION marketplace_product_preserve_identity()""",
    ),
    (
        "data_product",
        "guard_005_product_preserve_published_memberships",
        r"""CREATE TRIGGER guard_005_product_preserve_published_memberships BEFORE DELETE ON data_product FOR EACH ROW EXECUTE FUNCTION marketplace_product_preserve_published_memberships()""",
    ),
    (
        "data_product_asset",
        "guard_006_product_asset_claim",
        r"""CREATE TRIGGER guard_006_product_asset_claim BEFORE INSERT ON data_product_asset FOR EACH ROW EXECUTE FUNCTION marketplace_product_asset_claim()""",
    ),
    (
        "data_product_asset",
        "guard_007_product_publication_asset_insert",
        r"""CREATE TRIGGER guard_007_product_publication_asset_insert BEFORE INSERT ON data_product_asset FOR EACH ROW EXECUTE FUNCTION marketplace_product_publication_asset_insert()""",
    ),
    (
        "data_product_asset",
        "guard_008_product_asset_identity",
        r"""CREATE TRIGGER guard_008_product_asset_identity BEFORE UPDATE ON data_product_asset FOR EACH ROW EXECUTE FUNCTION marketplace_product_asset_identity()""",
    ),
    (
        "data_product_asset",
        "guard_009_product_publication_asset_delete",
        r"""CREATE TRIGGER guard_009_product_publication_asset_delete BEFORE DELETE ON data_product_asset FOR EACH ROW EXECUTE FUNCTION marketplace_product_publication_asset_delete()""",
    ),
    (
        "data_product_asset",
        "guard_010_product_asset_release",
        r"""CREATE TRIGGER guard_010_product_asset_release AFTER DELETE ON data_product_asset FOR EACH ROW EXECUTE FUNCTION marketplace_product_asset_release()""",
    ),
    (
        "data_product_family",
        "guard_011_product_family_no_update",
        r"""CREATE TRIGGER guard_011_product_family_no_update BEFORE UPDATE ON data_product_family FOR EACH ROW EXECUTE FUNCTION marketplace_product_family_no_update()""",
    ),
    (
        "data_product_release",
        "guard_012_product_release_identity",
        r"""CREATE TRIGGER guard_012_product_release_identity BEFORE INSERT ON data_product_release FOR EACH ROW EXECUTE FUNCTION marketplace_product_release_identity()""",
    ),
    (
        "data_product_release",
        "guard_013_product_release_actor_kind",
        r"""CREATE TRIGGER guard_013_product_release_actor_kind BEFORE INSERT ON data_product_release FOR EACH ROW EXECUTE FUNCTION marketplace_product_release_actor_kind()""",
    ),
    (
        "data_product_release",
        "guard_014_product_release_no_update",
        r"""CREATE TRIGGER guard_014_product_release_no_update BEFORE UPDATE ON data_product_release FOR EACH ROW EXECUTE FUNCTION marketplace_product_release_no_update()""",
    ),
    (
        "data_product_release",
        "guard_015_product_release_no_delete",
        r"""CREATE TRIGGER guard_015_product_release_no_delete BEFORE DELETE ON data_product_release FOR EACH ROW EXECUTE FUNCTION marketplace_product_release_no_delete()""",
    ),
    (
        "data_use_contract",
        "guard_016_trg_duc_requester_identity",
        r"""CREATE TRIGGER guard_016_trg_duc_requester_identity BEFORE UPDATE ON data_use_contract FOR EACH ROW EXECUTE FUNCTION marketplace_trg_duc_requester_identity()""",
    ),
    (
        "data_use_contract_revision",
        "guard_017_trg_duc_revision_no_update",
        r"""CREATE TRIGGER guard_017_trg_duc_revision_no_update BEFORE UPDATE ON data_use_contract_revision FOR EACH ROW EXECUTE FUNCTION marketplace_trg_duc_revision_no_update()""",
    ),
    (
        "data_use_contract_revision",
        "guard_018_trg_duc_revision_delete_guard",
        r"""CREATE TRIGGER guard_018_trg_duc_revision_delete_guard BEFORE DELETE ON data_use_contract_revision FOR EACH ROW EXECUTE FUNCTION marketplace_trg_duc_revision_delete_guard()""",
    ),
    (
        "external_agent",
        "guard_019_external_client_kind_immutable",
        r"""CREATE TRIGGER guard_019_external_client_kind_immutable BEFORE UPDATE ON external_agent FOR EACH ROW EXECUTE FUNCTION marketplace_external_client_kind_immutable()""",
    ),
    (
        "source_discovered_container",
        "guard_020_container_asset_source_insert",
        r"""CREATE TRIGGER guard_020_container_asset_source_insert BEFORE INSERT ON source_discovered_container FOR EACH ROW EXECUTE FUNCTION marketplace_container_asset_source_insert()""",
    ),
    (
        "source_discovered_container",
        "guard_021_container_asset_source_update",
        r"""CREATE TRIGGER guard_021_container_asset_source_update BEFORE UPDATE ON source_discovered_container FOR EACH ROW EXECUTE FUNCTION marketplace_container_asset_source_update()""",
    ),
    (
        "source_filter_group_policy",
        "guard_022_filter_group_policy_immutable_update",
        r"""CREATE TRIGGER guard_022_filter_group_policy_immutable_update BEFORE UPDATE ON source_filter_group_policy FOR EACH ROW EXECUTE FUNCTION marketplace_filter_group_policy_immutable_update()""",
    ),
    (
        "source_filter_group_policy",
        "guard_023_filter_group_policy_immutable_delete",
        r"""CREATE TRIGGER guard_023_filter_group_policy_immutable_delete BEFORE DELETE ON source_filter_group_policy FOR EACH ROW EXECUTE FUNCTION marketplace_filter_group_policy_immutable_delete()""",
    ),
    (
        "source_filter_group",
        "guard_024_filter_group_active_policy_insert",
        r"""CREATE TRIGGER guard_024_filter_group_active_policy_insert BEFORE INSERT ON source_filter_group FOR EACH ROW EXECUTE FUNCTION marketplace_filter_group_active_policy_insert()""",
    ),
    (
        "source_filter_group",
        "guard_025_filter_group_active_policy_update",
        r"""CREATE TRIGGER guard_025_filter_group_active_policy_update BEFORE UPDATE ON source_filter_group FOR EACH ROW EXECUTE FUNCTION marketplace_filter_group_active_policy_update()""",
    ),
    (
        "source_scan_domain_rule",
        "guard_026_source_scan_domain_rule_insert",
        r"""CREATE TRIGGER guard_026_source_scan_domain_rule_insert BEFORE INSERT ON source_scan_domain_rule FOR EACH ROW EXECUTE FUNCTION marketplace_source_scan_domain_rule_insert()""",
    ),
    (
        "source_scan_domain_rule",
        "guard_027_source_scan_domain_rule_update",
        r"""CREATE TRIGGER guard_027_source_scan_domain_rule_update BEFORE UPDATE ON source_scan_domain_rule FOR EACH ROW EXECUTE FUNCTION marketplace_source_scan_domain_rule_update()""",
    ),
    (
        "source_scan_domain_rule",
        "guard_028_source_scan_domain_rule_delete",
        r"""CREATE TRIGGER guard_028_source_scan_domain_rule_delete BEFORE DELETE ON source_scan_domain_rule FOR EACH ROW EXECUTE FUNCTION marketplace_source_scan_domain_rule_delete()""",
    ),
    (
        "source_scan_policy",
        "guard_029_scan_policy_immutable_update",
        r"""CREATE TRIGGER guard_029_scan_policy_immutable_update BEFORE UPDATE ON source_scan_policy FOR EACH ROW EXECUTE FUNCTION marketplace_scan_policy_immutable_update()""",
    ),
    (
        "source_scan_policy",
        "guard_030_scan_policy_immutable_delete",
        r"""CREATE TRIGGER guard_030_scan_policy_immutable_delete BEFORE DELETE ON source_scan_policy FOR EACH ROW EXECUTE FUNCTION marketplace_scan_policy_immutable_delete()""",
    ),
    (
        "source_scan_scope_rule",
        "guard_031_source_scan_scope_rule_insert",
        r"""CREATE TRIGGER guard_031_source_scan_scope_rule_insert BEFORE INSERT ON source_scan_scope_rule FOR EACH ROW EXECUTE FUNCTION marketplace_source_scan_scope_rule_insert()""",
    ),
    (
        "source_scan_scope_rule",
        "guard_032_source_scan_scope_rule_update",
        r"""CREATE TRIGGER guard_032_source_scan_scope_rule_update BEFORE UPDATE ON source_scan_scope_rule FOR EACH ROW EXECUTE FUNCTION marketplace_source_scan_scope_rule_update()""",
    ),
    (
        "source_scan_scope_rule",
        "guard_033_source_scan_scope_rule_delete",
        r"""CREATE TRIGGER guard_033_source_scan_scope_rule_delete BEFORE DELETE ON source_scan_scope_rule FOR EACH ROW EXECUTE FUNCTION marketplace_source_scan_scope_rule_delete()""",
    ),
    (
        "source_system",
        "guard_035_source_active_policy_insert",
        r"""CREATE TRIGGER guard_035_source_active_policy_insert BEFORE INSERT ON source_system FOR EACH ROW EXECUTE FUNCTION marketplace_source_active_policy_insert()""",
    ),
    (
        "source_system",
        "guard_036_source_active_policy_update",
        r"""CREATE TRIGGER guard_036_source_active_policy_update BEFORE UPDATE ON source_system FOR EACH ROW EXECUTE FUNCTION marketplace_source_active_policy_update()""",
    ),
    (
        "source_system_sync_run",
        "guard_037_sync_published_policy_insert",
        r"""CREATE TRIGGER guard_037_sync_published_policy_insert BEFORE INSERT ON source_system_sync_run FOR EACH ROW EXECUTE FUNCTION marketplace_sync_published_policy_insert()""",
    ),
    (
        "source_system_sync_run",
        "guard_038_sync_published_policy_update",
        r"""CREATE TRIGGER guard_038_sync_published_policy_update BEFORE UPDATE ON source_system_sync_run FOR EACH ROW EXECUTE FUNCTION marketplace_sync_published_policy_update()""",
    ),
    (
        "source_system_sync_run",
        "guard_039_mapping_snapshot_immutable",
        r"""CREATE TRIGGER guard_039_mapping_snapshot_immutable BEFORE UPDATE ON source_system_sync_run FOR EACH ROW EXECUTE FUNCTION marketplace_mapping_snapshot_immutable()""",
    ),
    (
        "source_system_sync_run",
        "guard_040_lineage_snapshot_immutable",
        r"""CREATE TRIGGER guard_040_lineage_snapshot_immutable BEFORE UPDATE ON source_system_sync_run FOR EACH ROW EXECUTE FUNCTION marketplace_lineage_snapshot_immutable()""",
    ),
    (
        "source_staged_change",
        "guard_unity_claims_delete",
        r"""CREATE TRIGGER guard_unity_claims_delete AFTER DELETE ON source_staged_change REFERENCING OLD TABLE AS old_claims FOR EACH STATEMENT EXECUTE FUNCTION marketplace_guard_unity_claims()""",
    ),
    (
        "source_staged_change",
        "guard_unity_claims_insert",
        r"""CREATE TRIGGER guard_unity_claims_insert AFTER INSERT ON source_staged_change REFERENCING NEW TABLE AS new_claims FOR EACH STATEMENT EXECUTE FUNCTION marketplace_guard_unity_claims()""",
    ),
    (
        "source_staged_change",
        "guard_unity_claims_update",
        r"""CREATE TRIGGER guard_unity_claims_update AFTER UPDATE ON source_staged_change REFERENCING OLD TABLE AS old_claims NEW TABLE AS new_claims FOR EACH STATEMENT EXECUTE FUNCTION marketplace_guard_unity_claims()""",
    ),
    (
        "source_staged_observation",
        "guard_unity_frozen_delete",
        r"""CREATE TRIGGER guard_unity_frozen_delete AFTER DELETE ON source_staged_observation REFERENCING OLD TABLE AS old_input FOR EACH STATEMENT EXECUTE FUNCTION marketplace_guard_unity_frozen_input()""",
    ),
    (
        "source_staged_page",
        "guard_unity_frozen_delete",
        r"""CREATE TRIGGER guard_unity_frozen_delete AFTER DELETE ON source_staged_page REFERENCING OLD TABLE AS old_input FOR EACH STATEMENT EXECUTE FUNCTION marketplace_guard_unity_frozen_input()""",
    ),
    (
        "source_staged_observation",
        "guard_unity_frozen_insert",
        r"""CREATE TRIGGER guard_unity_frozen_insert AFTER INSERT ON source_staged_observation REFERENCING NEW TABLE AS new_input FOR EACH STATEMENT EXECUTE FUNCTION marketplace_guard_unity_frozen_input()""",
    ),
    (
        "source_staged_page",
        "guard_unity_frozen_insert",
        r"""CREATE TRIGGER guard_unity_frozen_insert AFTER INSERT ON source_staged_page REFERENCING NEW TABLE AS new_input FOR EACH STATEMENT EXECUTE FUNCTION marketplace_guard_unity_frozen_input()""",
    ),
    (
        "source_staged_observation",
        "guard_unity_frozen_update",
        r"""CREATE TRIGGER guard_unity_frozen_update AFTER UPDATE ON source_staged_observation REFERENCING OLD TABLE AS old_input NEW TABLE AS new_input FOR EACH STATEMENT EXECUTE FUNCTION marketplace_guard_unity_frozen_input()""",
    ),
    (
        "source_staged_page",
        "guard_unity_frozen_update",
        r"""CREATE TRIGGER guard_unity_frozen_update AFTER UPDATE ON source_staged_page REFERENCING OLD TABLE AS old_input NEW TABLE AS new_input FOR EACH STATEMENT EXECUTE FUNCTION marketplace_guard_unity_frozen_input()""",
    ),
    (
        "source_staged_population",
        "guard_unity_population_delete",
        r"""CREATE TRIGGER guard_unity_population_delete AFTER DELETE ON source_staged_population REFERENCING OLD TABLE AS old_input FOR EACH STATEMENT EXECUTE FUNCTION marketplace_guard_unity_frozen_input()""",
    ),
    (
        "source_staged_population",
        "guard_unity_population_insert",
        r"""CREATE TRIGGER guard_unity_population_insert AFTER INSERT ON source_staged_population REFERENCING NEW TABLE AS new_input FOR EACH STATEMENT EXECUTE FUNCTION marketplace_guard_unity_frozen_input()""",
    ),
    (
        "source_staged_population",
        "guard_unity_population_update",
        r"""CREATE TRIGGER guard_unity_population_update AFTER UPDATE ON source_staged_population REFERENCING OLD TABLE AS old_input NEW TABLE AS new_input FOR EACH STATEMENT EXECUTE FUNCTION marketplace_guard_unity_frozen_input()""",
    ),
    (
        "asset",
        "invalidate_unity_targets_delete",
        r"""CREATE TRIGGER invalidate_unity_targets_delete AFTER DELETE ON asset REFERENCING OLD TABLE AS old_assets FOR EACH STATEMENT EXECUTE FUNCTION marketplace_invalidate_unity_targets()""",
    ),
    (
        "asset",
        "invalidate_unity_targets_update",
        r"""CREATE TRIGGER invalidate_unity_targets_update AFTER UPDATE ON asset REFERENCING OLD TABLE AS old_assets NEW TABLE AS new_assets FOR EACH STATEMENT EXECUTE FUNCTION marketplace_invalidate_unity_targets()""",
    ),
    (
        "source_system_sync_run",
        "protect_scan_performance_settings",
        r"""CREATE TRIGGER protect_scan_performance_settings BEFORE UPDATE ON source_system_sync_run FOR EACH ROW EXECUTE FUNCTION protect_scan_performance_settings()""",
    ),
)


def upgrade() -> None:
    # Every table and relationship exists before guards bind to its final shape.
    for _name, definition in FUNCTIONS:
        execute(definition)
    for _table, _name, definition in TRIGGERS:
        execute(definition)


def downgrade() -> None:
    # Never strip protections from retained catalogue, staging or audit evidence.
    require_empty_business_data()
    for table, name, _definition in reversed(TRIGGERS):
        execute(f'DROP TRIGGER "{name}" ON "{table}"')
    for name, _definition in reversed(FUNCTIONS):
        execute(f'DROP FUNCTION "{name}"()')

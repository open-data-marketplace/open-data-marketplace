"""Provisional SQL matching and change receipts; ordinary Asset services remain authoritative."""

import json
from collections.abc import Mapping
from time import perf_counter
from typing import TYPE_CHECKING
from urllib.parse import quote

from pydantic import JsonValue, TypeAdapter
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetAttributeType, AssetAttributeValue, AssetType
from app.assets.source_metadata import provider_fields
from app.connectors.errors import ConnectorDiscoveryError
from app.connectors.models import DiscoveredAsset, DiscoveryBatch
from app.data_products.release_compatibility import connector_schema_facts
from app.source_systems.scan_evaluator import evaluate
from app.source_systems.telemetry import coordination_metric, current_scan, phase
from app.unity_catalog.connector.fingerprints import (
    VERSION,
    application_fingerprint,
    fingerprint,
    source_document,
)
from app.unity_catalog.sync.comparison_queries import MATCH, MISSING
from app.unity_catalog.sync.staging_model import StagedChange, StagedDiscovery

if TYPE_CHECKING:
    from app.source_systems.sync_service import RunContext
    from app.unity_catalog.sync.staging_store import StagingStore

JSON_OBJECT = TypeAdapter(dict[str, JsonValue])
LEVELS = (
    ("catalog",),
    ("schema",),
    ("table", "view", "volume"),
    ("column", "directory", "file"),
)
CATEGORIES = frozenset(
    {"new", "changed", "unchanged", "renamed_moved", "withheld", "potentially_missing"}
)

# Resolve only the supplied names through existing global locator/observation
# points. Run predicates cannot entice a fresh-run plan into a prefix scan.
_BATCH_CLAIM_POINTS = text("""
SELECT wanted.name,o.id observation_id,p.*
FROM unnest(CAST(:keys AS text[]),CAST(:names AS text[]))
 WITH ORDINALITY wanted(locator_key,name,position)
LEFT JOIN LATERAL (
 SELECT id FROM source_staged_observation o
 WHERE o.locator_key=wanted.locator_key COLLATE "C" AND o.run_id+0=:run
  AND o.epoch=:epoch AND o.locator=wanted.name COLLATE "C" LIMIT 2
) o ON true
LEFT JOIN LATERAL (
 WITH point AS MATERIALIZED (
  SELECT id claim_id,observation_id linked_observation,run_id,epoch,key,category,fingerprint_version
  FROM source_staged_change WHERE observation_id=o.id LIMIT 2
 ) SELECT * FROM point
) p ON true ORDER BY wanted.position,o.id,p.claim_id
""")


def _batch_records(
    db: Session, state: StagedDiscovery, names: list[str]
) -> list[StagedChange]:
    # Match detached metadata back to immutable claims without loading a whole
    # run. The application transaction still locks/revalidates mutable targets.
    from app.unity_catalog.sync.staging_store import digest

    if not names:
        return []
    if len(set(names)) != len(names):
        raise ComparisonMismatch()
    rows = db.execute(
        _BATCH_CLAIM_POINTS,
        {
            "run": state.run_id,
            "epoch": state.epoch,
            "keys": [digest(name) for name in names],
            "names": names,
        },
    ).mappings()
    selected: dict[str, int] = {}
    for row in rows:
        # Exact locator checks follow the hash accelerator; absent, ambiguous
        # or foreign links cannot disappear into a last-writer-wins dictionary.
        if (
            row["name"] in selected
            or row["observation_id"] is None
            or row["claim_id"] is None
            or row["linked_observation"] != row["observation_id"]
            or row["run_id"] != state.run_id
            or row["epoch"] != state.epoch
            or row["key"] != "o:" + str(row["observation_id"])
            or row["fingerprint_version"] != VERSION
            or row["category"] not in CATEGORIES
            or row["category"] == "potentially_missing"
        ):
            raise ComparisonMismatch()
        selected[row["name"]] = row["claim_id"]
    if len(selected) != len(names):
        raise ComparisonMismatch()
    records = list(
        db.scalars(select(StagedChange).where(StagedChange.id.in_(selected.values())))
    )
    if len(records) != len(selected) or any(
        selected.get(record.locator) != record.id for record in records
    ):
        raise ComparisonMismatch()
    return records


class ComparisonMismatch(ConnectorDiscoveryError):
    # A missing, contradictory or stale classification must never be reported as equivalent.
    user_message = "Unity staged comparison is incomplete or differs from ordinary Asset application"


def _integer(value: JsonValue) -> int:
    # Invalid checkpoint state fails explicitly instead of silently restarting a partial comparison.
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ComparisonMismatch()
    return value


def _decision(store: "StagingStore", name: str, kind: str):
    # Reuse pinned policy evaluation without fetching remote metadata or broadening application grants.
    from app.source_systems.model import SourceSystem
    from app.source_systems.sync_service import _chain

    source = SourceSystem(code=store.context.source_code, source_type="unity_catalog")
    return evaluate(
        store.context.evaluation,
        _chain(store.context, source, name, kind),
        store.context.source_domain_id,
    )


def _attributes(db: Session, ids: list[int]):
    # One indexed query loads current typed values for this bounded match set, including steward-edited technical values.
    result: dict[int, dict[str, list[JsonValue]]] = {}
    versions: dict[int, list[tuple[int, str]]] = {}
    rows = (
        db.execute(
            select(
                AssetAttributeValue,
                AssetAttributeType,
                func.to_char(
                    AssetAttributeValue.updated_at, 'YYYY-MM-DD"T"HH24:MI:SS.US'
                ),
            )
            .join(
                AssetAttributeType,
                AssetAttributeValue.attribute_type_id == AssetAttributeType.id,
            )
            .where(AssetAttributeValue.asset_id.in_(ids))
            .order_by(
                AssetAttributeValue.asset_id,
                AssetAttributeValue.attribute_type_id,
                AssetAttributeValue.position,
                AssetAttributeValue.id,
            )
        )
        if ids
        else ()
    )
    for value, definition, updated_at in rows:
        versions.setdefault(value.asset_id, []).append((value.id, updated_at))
        observed = next(
            (
                getattr(value, key)
                for key in (
                    "value_string",
                    "value_text",
                    "value_integer",
                    "value_decimal",
                    "value_boolean",
                    "value_date",
                    "value_datetime",
                    "value_json",
                )
                if getattr(value, key) is not None
            ),
            None,
        )
        result.setdefault(value.asset_id, {}).setdefault(definition.code, []).append(
            observed
        )
    # Child row versions detect edits even when a direct value update leaves its parent timestamp untouched.
    for rows in versions.values():
        rows.sort(key=lambda version: version[0])
    return result, versions


def _projection(
    item: DiscoveredAsset, target: dict, token: str, root: str, parent_kind: str | None
):
    # Predict the established receipt merge, never treating a steward's effective description as provider text.
    old = (target.get("metadata_json") or {}).get("_source_sync") or {}
    owner = provider_fields(old, item, new=not target)
    owner.update(
        connector_type="unity_catalog",
        scope_root=root,
        container_type=parent_kind,
        identity_base=token.split(":g:", 1)[0],
    )
    owner["schema_observation"] = {
        "facts": connector_schema_facts(
            {
                "_source_sync": {
                    "connector_type": "unity_catalog",
                    "properties": item.metadata_json or {},
                    "attributes": item.attributes,
                }
            },
            item.asset_type_code,
        )
    }
    before = {
        "owner": old,
        "description": target.get("description"),
        "external_url": target.get("external_url"),
    }
    description = target.get("description")
    if (
        not target
        or (
            owner["field_ownership"].get("description")
            if isinstance(owner["field_ownership"], dict)
            else None
        )
        == "source"
        and "description" in item.model_fields_set
    ):
        description = item.description
    after = {
        "owner": owner,
        "description": description,
        "external_url": item.external_url
        if item.external_url is not None
        else target.get("external_url"),
    }
    return application_fingerprint(before), application_fingerprint(after)


def _record(
    store: "StagingStore",
    db: Session,
    row: Mapping,
    values: dict,
    definitions: dict,
    versions: dict,
) -> dict:
    # Matching is already done by SQL; this bounded pure projection reuses ownership and policy semantics.
    item = DiscoveredAsset.model_validate(row["payload"])
    root, _ = store.context.policy.identity(item)
    token = row["resolved_token"]
    target = row["target"] or {}
    reason = row["problem"] or "eligible"
    decision = _decision(store, row["locator"], row["object_type"])
    if not decision.eligible or store.context.job_kind == "discovery":
        reason = "policy_excluded"
    if (
        target
        and row["target_kind"] != item.asset_type_code
        and {row["target_kind"], item.asset_type_code} != {"table", "view"}
    ):
        reason = "unsupported_type_evolution"
    from app.external_applications.scan_service import execution_receipt

    receipt = execution_receipt(db, store.context.run_id)
    if (
        receipt is not None
        and target
        and (
            not (
                target.get("external_qualified_name") == receipt.qualified_name
                or str(target.get("external_qualified_name") or "").startswith(
                    receipt.qualified_name + "/"
                )
            )
            or target.get("data_domain_id") not in (None, receipt.original_domain_id)
            or target.get("assignment_mode") in {"enterprise_shared", "unassigned"}
        )
    ):
        reason = "application_boundary"
    parent_kind = row["parent_kind"] if item.asset_type_code == "column" else None
    before, after = _projection(
        item, target, token or item.external_id or "", root, parent_kind
    )
    attribute_changed = False
    for code, incoming in item.attributes.items():
        definition = definitions.get((item.asset_type_code, code))
        if definition is not None:
            from app.assets.attribute_values import normalize_value

            expected = normalize_value(
                definition.data_type, definition.is_multi_value, incoming
            )
            actual = values.get(row["matched_id"], {}).get(code, [])
            attribute_changed |= bool(target and actual != expected)
    moved = bool(
        target
        and (
            target["name"] != item.name
            or target["external_qualified_name"] != item.external_qualified_name
        )
    )
    with phase("source_fingerprinting"):
        source_hash = fingerprint(
            source_document(
                row["payload"], row["availability"], row["collected_lineage"]
            )
        )
    return {
        "run_id": store.context.run_id,
        "epoch": row["epoch"],
        "key": "o:" + str(row["id"]),
        "observation_id": row["id"],
        "matched_asset_id": row["matched_id"],
        "resolved_identity": token,
        "locator": row["locator"],
        "category": "pending",
        "reason": reason,
        "fingerprint_version": VERSION,
        "source_fingerprint": source_hash,
        "application_before": before if target else None,
        "application_after": after,
        "target_state": {
            "attribute_versions": versions.get(row["matched_id"], []),
            **{
                key: target.get(key)
                for key in (
                    "id",
                    "updated_at",
                    "status",
                    "external_id",
                    "external_qualified_name",
                    "asset_type_id",
                    "scan_eligible",
                    "data_domain_id",
                    "assignment_mode",
                )
            },
        },
        "facts": {
            "object_type": item.asset_type_code,
            "selected_scope_held": bool(row["held"]),
            "renamed_or_moved": moved,
            "attributes_changed": attribute_changed,
            "type_changed": bool(target and row["target_kind"] != item.asset_type_code),
            "legacy_adoption": bool(
                target
                and row["matched_id"] in (row["alias_ids"] or [])
                and row["canonical_id"] is None
                and row["matched_id"] != row["name_id"]
            ),
            "match_method": "new"
            if not target
            else "canonical"
            if row["matched_id"] == row["canonical_id"]
            else "generation"
            if row["matched_id"] == row["name_id"]
            else "legacy",
            "lifecycle_restoration": target.get("status") == "missing",
            "prior_fingerprint_version": row["prior_version"],
            "previous_source_fingerprint": row["prior_fingerprint"],
        },
    }


def _insert(db: Session, records: list[dict]) -> None:
    # Categories partition observations; overlapping metadata/move/type facts remain independent booleans.
    if not records:
        return
    identifiers = list(
        db.scalars(
            insert(StagedChange.__table__)
            .on_conflict_do_nothing(constraint="uq_staged_change_key")
            .returning(StagedChange.id),
            records,
        )
    )
    if not identifiers:
        # A committed receipt replay has already classified these identities; never revisit other pending units.
        return
    db.execute(
        text("""WITH batch AS MATERIALIZED (
       SELECT id,matched_asset_id,application_before,application_after,facts,fingerprint_version,source_fingerprint
       FROM source_staged_change WHERE id=ANY(:ids)
      ) UPDATE source_staged_change ch SET category=CASE
       WHEN ch.reason<>'eligible' THEN 'withheld'
       WHEN ch.matched_asset_id IS NULL THEN 'new'
       WHEN (ch.facts->>'renamed_or_moved')::boolean THEN 'renamed_moved'
       WHEN proof.application_changed OR proof.provider_changed THEN 'changed' ELSE 'unchanged' END,
      reason=CASE WHEN ch.reason<>'eligible' THEN ch.reason
       WHEN ch.matched_asset_id IS NULL THEN 'no_existing_identity'
       WHEN (ch.facts->>'renamed_or_moved')::boolean THEN 'stable_identity_locator_changed'
       WHEN proof.provider_changed THEN 'provider_observation_changed'
       WHEN proof.application_changed THEN 'application_receipt_changed'
       WHEN proof.fingerprint_initialized THEN 'provider_baseline_initialized'
       ELSE 'provider_and_application_unchanged' END,
      facts=ch.facts||jsonb_build_object('metadata_changed',proof.metadata_changed,
        'application_changed',proof.application_changed,'provider_changed',proof.provider_changed,
        'fingerprint_initialized',proof.fingerprint_initialized)
      FROM (
       SELECT id, matched_asset_id IS NOT NULL AND application_before IS DISTINCT FROM application_after metadata_changed,
        matched_asset_id IS NOT NULL AND (application_before IS DISTINCT FROM application_after
          OR (facts->>'attributes_changed')::boolean OR (facts->>'renamed_or_moved')::boolean) application_changed,
        CASE WHEN (facts->>'prior_fingerprint_version')::int=fingerprint_version
         THEN source_fingerprint IS DISTINCT FROM facts->>'previous_source_fingerprint' END provider_changed,
        (facts->>'prior_fingerprint_version')::int IS DISTINCT FROM fingerprint_version fingerprint_initialized
       FROM batch
      ) proof WHERE ch.id=proof.id"""),
        # Only newly inserted rows from this source-fenced unit are eligible, regardless of stale table statistics.
        {"ids": identifiers},
    )


def _refresh_change_statistics(db: Session) -> None:
    # Planner maintenance must not fail a valid classification or cancel an autovacuum holding the same table lock.
    from app.core.database.errors import sqlstate

    with phase("staging_statistics"):
        try:
            with db.begin_nested():
                # A short local lock budget yields to concurrent maintenance; the normal lock budget resumes for domain work.
                previous = db.scalar(text("SELECT current_setting('lock_timeout')"))
                db.execute(text("SET LOCAL lock_timeout='100ms'"))
                db.execute(
                    text("""ANALYZE source_staged_change
                    (run_id,epoch,id,observation_id,matched_asset_id,applied_asset_id,
                     locator,category,reason,fingerprint_version)""")
                )
                db.execute(
                    text("SELECT set_config('lock_timeout', :value, true)"),
                    {"value": previous},
                )
            coordination_metric("comparison_statistics_refreshed")
        except DBAPIError as error:
            if sqlstate(error) not in {"57014", "55P03"}:
                raise
            # SAVEPOINT rollback restores timeout settings and leaves mandatory comparison/authority checks intact.
            coordination_metric("comparison_statistics_deferred")


def calculate(store: "StagingStore") -> None:
    # Every cursor and its rows commit together; recovery never recalculates earlier rows against already applied state.
    if store.settings.comparison_mode == "off":
        return
    started = perf_counter()
    measurement = current_scan.get()
    sql_before = (
        measurement.database.get("queries", 0) if measurement is not None else 0
    )
    with store.transaction() as (db, run):
        state = db.get_one(StagedDiscovery, run.id)
        status = dict(state.comparison)
        if not status or status.get("mode") == "off":
            return
        if status.get("version") != VERSION:
            raise ComparisonMismatch()
        if status.get("status") in {"calculated", "verified"}:
            return
        if (
            state.phase != "accepted"
            or state.source_id != store.context.source_id
            or state.epoch < 1
        ):
            raise ComparisonMismatch()
        progress = dict(state.comparison)
        progress.setdefault("input_logical_bytes", state.bytes_reserved)
        progress["attempts"] = _integer(progress.get("attempts", 0)) + 1
        state.comparison = progress
        # Statistics are refreshed only for accepted staging, after bulk discovery; no Asset maintenance is performed.
        if state.attempts >= 1000:
            try:
                with db.begin_nested():
                    db.execute(
                        text(
                            "ANALYZE source_staged_conflict (run_id,epoch,locator), source_staged_population (run_id,epoch,locator,status)"
                        )
                    )
            except DBAPIError as error:
                from app.core.database.errors import sqlstate

                if sqlstate(error) not in {"57014", "55P03"}:
                    raise
                coordination_metric("comparison_scope_statistics_deferred")
    while True:
        with store.transaction() as (db, run):
            state = db.get_one(StagedDiscovery, run.id)
            progress = dict(state.comparison)
            level = _integer(progress.get("level", 0))
            cursor = _integer(progress.get("cursor", 0))
            if level >= len(LEVELS):
                break
            rows = (
                db.execute(
                    text(MATCH),
                    {
                        "run": run.id,
                        "epoch": state.epoch,
                        "source": store.context.source_id,
                        "cursor": cursor,
                        "limit": store.settings.comparison_batch_size,
                        "kinds": list(LEVELS[level]),
                    },
                )
                .mappings()
                .all()
            )
            ids = [r["matched_id"] for r in rows if r["matched_id"] is not None]
            attributes, versions = _attributes(db, ids)
            definitions = {
                (kind, definition.code): definition
                for definition, kind in db.execute(
                    select(AssetAttributeType, AssetType.code)
                    .join(AssetType, AssetType.id == AssetAttributeType.asset_type_id)
                    .where(AssetAttributeType.is_active.is_(True))
                )
            }
            records = [
                _record(store, db, row, attributes, definitions, versions)
                for row in rows
            ]
            if records:
                store._reserve(
                    db,
                    state,
                    len(json.dumps(records).encode()) + 512 * len(records),
                    0,
                    pages=0,
                )
            _insert(db, records)
            progress.update(
                level=level if rows else level + 1, cursor=rows[-1]["id"] if rows else 0
            )
            state.comparison = progress
    with store.transaction() as (db, run):
        state = db.get_one(StagedDiscovery, run.id)
        if state.attempts >= 1000:
            # A first import has no matched targets; refresh after classification so the next scan cannot reuse that distribution.
            _refresh_change_statistics(db)
    _missing(store)
    from app.unity_catalog.sync.comparison_units import summarize

    summary = summarize(store)
    with store.transaction() as (db, run):
        state = db.get_one(StagedDiscovery, run.id)
        # Only complete receipt-backed summaries can make the provisional change set available to application.
        state.comparison = JSON_OBJECT.validate_python(
            {
                **state.comparison,
                "status": "calculated",
                "counts": summary.counts,
                "overlapping_facts": summary.facts,
                "unique_identity_claims": summary.identities,
                "observation_versions": summary.observations,
                "seconds": float(str(state.comparison.get("seconds", 0)))
                + perf_counter()
                - started,
                "sql_operations": int(
                    measurement.database.get("queries", 0) - sql_before
                )
                if measurement is not None
                else None,
                "staging_rows": summary.changes,
                "change_logical_bytes": state.bytes_reserved
                - _integer(state.comparison.get("input_logical_bytes", 0)),
            }
        )
        if measurement is not None:
            measurement.comparison = dict(state.comparison)


def _missing(store: "StagingStore") -> None:
    # Pin a finite source frontier before any matched-ID or namespace work; empty sources never read the staged target set.
    from app.unity_catalog.sync.comparison_queries import (
        MISSING_FRONTIER,
        MISSING_WINDOW,
    )
    from app.unity_catalog.sync.comparison_units import (
        Missing,
        input_id,
        load,
        measured,
        save,
    )

    with store.transaction() as (db, run):
        state = db.get_one(StagedDiscovery, run.id)
        checkpoint = load(db, state, "missing", Missing)
        if checkpoint is None:
            upper = (
                db.scalar(text(MISSING_FRONTIER), {"source": store.context.source_id})
                or 0
            )
            checkpoint = Missing(
                input_id=input_id(state), epoch=state.epoch, upper=upper, done=not upper
            )
            save(db, state, "missing", checkpoint)
    if checkpoint.done:
        return
    while True:
        with measured("missing"), store.transaction() as (db, run):
            state = db.get_one(StagedDiscovery, run.id)
            checkpoint = load(db, state, "missing", Missing)
            if checkpoint is None:
                raise ComparisonMismatch()
            if checkpoint.done:
                return
            ids = db.scalars(
                text(MISSING_WINDOW),
                {
                    "source": store.context.source_id,
                    "cursor": checkpoint.cursor,
                    "upper": checkpoint.upper,
                    "limit": store.settings.comparison_batch_size,
                },
            ).all()
            if not ids:
                checkpoint.done = True
                checkpoint.sequence += 1
                save(db, state, "missing", checkpoint)
                return
            rows = (
                db.execute(
                    text(MISSING),
                    {
                        "run": run.id,
                        "epoch": state.epoch,
                        "source": store.context.source_id,
                        "cursor": checkpoint.cursor,
                        "window_end": ids[-1],
                        "limit": store.settings.comparison_batch_size,
                        "started": store.context.started_at,
                        "all_catalogs": store.context.scope.catalogs is None,
                        "catalogs": [
                            quote(n, safe="")
                            for n in store.context.scope.catalogs or ()
                        ],
                        "all_schemas": store.context.scope.schemas is None,
                        "schemas": [
                            quote(n, safe="") for n in store.context.scope.schemas or ()
                        ],
                    },
                )
                .mappings()
                .all()
            )
            records = []
            for row in rows:
                target, kind = row["target"], row["object_type"]
                name = target["external_qualified_name"]
                try:
                    root = store.context.policy.scope_root(name)
                except ConnectorDiscoveryError:
                    continue
                if (
                    store.context.job_kind == "discovery"
                    or not store.context.policy.includes_missing(
                        kind,
                        name,
                        (target.get("metadata_json") or {}).get("_source_sync") or {},
                        {root},
                    )
                    or not _decision(store, name, kind).eligible
                ):
                    continue
                records.append(
                    {
                        "run_id": run.id,
                        "epoch": state.epoch,
                        "key": "a:" + str(row["id"]),
                        "matched_asset_id": row["id"],
                        "locator": name,
                        "category": "potentially_missing",
                        "reason": "complete_population_absence",
                        "fingerprint_version": VERSION,
                        "facts": {},
                        "target_state": {
                            key: target[key]
                            for key in (
                                "id",
                                "updated_at",
                                "status",
                                "external_id",
                                "external_qualified_name",
                            )
                        },
                    }
                )
            if records:
                store._reserve(
                    db,
                    state,
                    len(json.dumps(records).encode()) + 512 * len(records),
                    0,
                    pages=0,
                )
                db.execute(
                    insert(StagedChange.__table__).on_conflict_do_nothing(
                        constraint="uq_staged_change_key"
                    ),
                    records,
                )
            # Advance over checked matches and withheld rows too; an empty result is not the end of the source inventory.
            checkpoint.cursor = ids[-1]
            checkpoint.checked += len(ids)
            checkpoint.classified += len(records)
            checkpoint.sequence += 1
            save(db, state, "missing", checkpoint)
            from app.source_systems.progress import record_activity

            record_activity(
                run,
                "reading",
                f"Missing comparison: {checkpoint.checked} source candidates checked; {checkpoint.classified} potential missing objects. No lifecycle changes applied.",
            )
            state.comparison = {**state.comparison, "missing_cursor": checkpoint.cursor}


def before_batch(db: Session, context: "RunContext", batch: DiscoveryBatch) -> None:
    # The existing scanner remains the oracle: compare against its single mutating path, never a shadow upsert.
    db.info.pop("unity_comparison_batch", None)
    db.info.pop("unity_comparison_verify", None)
    if context.discovery_mode != "staged":
        return
    state = db.get_one(StagedDiscovery, context.run_id)
    if state.comparison.get("mode") not in {"calculate", "verify"}:
        return
    if state.comparison.get("status") != "calculated":
        raise ComparisonMismatch()
    names = [item.external_qualified_name for item in batch.assets]
    records = _batch_records(db, state, names)
    if (
        state.comparison.get("mode") == "verify"
        and names
        and state.comparison.get("application_mode", "legacy") != "bulk"
    ):
        # Detect intervening target changes under the same transaction/lease fence used by ordinary application.
        stale = db.scalar(
            text("""WITH chosen AS MATERIALIZED (
          SELECT p.* FROM unnest(CAST(:claims AS bigint[])) wanted(id)
          CROSS JOIN LATERAL (
           SELECT id,matched_asset_id,target_state,category,observation_id
           FROM source_staged_change WHERE id=wanted.id LIMIT 1
          ) p
         ) SELECT ch.id FROM chosen ch LEFT JOIN asset a ON a.id=ch.matched_asset_id
         WHERE ch.category<>'withheld' AND ch.observation_id IS NOT NULL
          AND ch.matched_asset_id IS NOT NULL AND (a.id IS NULL OR a.updated_at IS DISTINCT FROM (ch.target_state->>'updated_at')::timestamp
           OR coalesce((SELECT jsonb_agg(jsonb_build_array(v.id,to_char(v.updated_at,'YYYY-MM-DD"T"HH24:MI:SS.US')) ORDER BY v.id)
             FROM asset_attribute_value v WHERE v.asset_id=a.id),'[]'::jsonb) IS DISTINCT FROM ch.target_state->'attribute_versions')
         LIMIT 1"""),
            {"claims": [record.id for record in records]},
        )
        if stale is not None:
            raise ComparisonMismatch()
    db.info["unity_comparison_batch"] = {row.locator: row for row in records}
    db.info["unity_comparison_verify"] = state.comparison.get("mode") == "verify"


def check_match(
    db: Session, item: DiscoveredAsset, existing: Asset | None, token: str | None
) -> None:
    # Read the ordinary matcher result before any upsert; persisted matching must agree exactly, including legacy adoption.
    if db.info.get("unity_comparison_verify") is not True:
        return
    with phase("comparison_verification"):
        record = db.info.get("unity_comparison_batch", {}).get(
            item.external_qualified_name
        )
        if (
            record is None
            or record.category == "withheld"
            or record.matched_asset_id != (existing.id if existing else None)
            or record.resolved_identity != token
        ):
            raise ComparisonMismatch()


def after_asset(
    db: Session, item: DiscoveredAsset, asset: Asset, category: str
) -> None:
    # Commit the equivalence receipt with the one real Asset transaction, so a crash cannot double-count verification.
    records = db.info.get("unity_comparison_batch")
    if not isinstance(records, dict):
        return
    with phase("comparison_verification"):
        record = records.get(item.external_qualified_name)
        if record is None:
            raise ComparisonMismatch()
        expected = (
            "assets_created"
            if record.category == "new"
            else "assets_updated"
            if record.facts.get("application_changed")
            else "assets_unchanged"
        )
        if db.info.get("unity_comparison_verify") and expected != category:
            raise ComparisonMismatch()
        if db.info.get("unity_comparison_verify") is True:
            # Equal counters alone do not prove equal metadata: verify the actual receipt and every reported typed value.
            actual = {
                "owner": (asset.metadata_json or {}).get("_source_sync") or {},
                "description": asset.description,
                "external_url": asset.external_url,
            }
            if (
                application_fingerprint(actual) != record.application_after
                or asset.name != item.name
                or asset.external_qualified_name != item.external_qualified_name
                or asset.external_id != record.resolved_identity
                or asset.asset_type.code != item.asset_type_code
            ):
                raise ComparisonMismatch()
            from app.assets.attribute_values import (
                normalize_value,
                read_value,
                serialize_value,
            )
            from app.assets.source_batch import current_batch

            batch = current_batch(db, asset.source_system_id)
            definitions = (
                batch.definitions.get(asset.asset_type_id)
                if batch is not None
                else None
            )
            if definitions is None:
                definitions = list(
                    db.scalars(
                        select(AssetAttributeType).where(
                            AssetAttributeType.asset_type_id == asset.asset_type_id,
                            AssetAttributeType.is_active.is_(True),
                        )
                    )
                )
            values = batch.values.get(asset.id) if batch is not None else None
            if values is None:
                values = list(
                    db.scalars(
                        select(AssetAttributeValue)
                        .where(AssetAttributeValue.asset_id == asset.id)
                        .order_by(AssetAttributeValue.position)
                    )
                )
            for definition in definitions:
                if definition.code not in item.attributes:
                    continue
                normalized = normalize_value(
                    definition.data_type,
                    definition.is_multi_value,
                    item.attributes[definition.code],
                )
                stored = sorted(
                    (
                        value
                        for value in values
                        if value.attribute_type_id == definition.id
                    ),
                    key=lambda value: value.position,
                )
                if serialize_value(definition.is_multi_value, normalized) != read_value(
                    definition.data_type, definition.is_multi_value, stored
                ):
                    raise ComparisonMismatch()
        record.applied_asset_id = asset.id
        record.verified = bool(db.info.get("unity_comparison_verify"))
        record.facts = {
            **record.facts,
            "application_category": category,
            "applied_asset_id": asset.id,
        }


def finish(db: Session, context: "RunContext") -> None:
    # Completion claims equivalence only after positive and missing-candidate assertions all agree with normal replay.
    if context.discovery_mode != "staged":
        return
    state = db.get_one(StagedDiscovery, context.run_id)
    if state.comparison.get("mode") == "off" or not state.comparison:
        return
    from app.source_systems.model import SourceSystemSyncRun

    if state.comparison.get("status") != "calculated":
        raise ComparisonMismatch()
    if state.comparison.get("mode") == "verify":
        from app.unity_catalog.sync.readiness import require

        run = db.get_one(SourceSystemSyncRun, context.run_id)
        # Current guard locks serialize target invalidation with this terminal commit; no global absence probe remains.
        require(db, state, run, "applied")
        require(db, state, run, "missing")
        state.comparison = {**state.comparison, "status": "verified"}
    measurement = current_scan.get()
    if measurement is not None:
        measurement.comparison = dict(state.comparison)

"""MongoDB declared view/pipeline dependencies; no document reads, pipeline execution or field-name inference."""

from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING

import pymongo
from bson import Binary
from pymongo.errors import PyMongoError

from app.connectors.lineage import (
    LineageCapability,
    LineageIdentity,
    LineageObservation,
)
from app.connectors.mongodb.mapping import qualified_name, stable_id
from app.connectors.native_lineage import (
    DependencyCoverageError,
    NativeDependencyProvider,
    checkpoint,
    identity_parts,
)

if TYPE_CHECKING:
    from app.connectors.mongodb.connector import MongoDBMetadataConnector


def capability() -> LineageCapability:
    # These are source-declared derivations, not executed aggregation history or inferred ObjectId references.
    return LineageCapability(
        supported=True,
        provider="mongodb_declared_view_dependencies",
        label="MongoDB declared view dependencies",
        granularity=["collection", "view"],
        reason="Reads viewOn and explicit $lookup/$graphLookup/$unionWith collection references in stored view pipelines. Does not execute pipelines, sample documents, infer ID-field links or claim field-level/runtime lineage.",
    )


def dependencies(pipeline: object, *, depth: int = 0) -> set[str]:
    # Only documented stage positions carry collection references; expressions/strings are never searched heuristically.
    if not isinstance(pipeline, list) or depth > 16 or len(pipeline) > 2000:
        raise DependencyCoverageError("partial", "unsupported_view_pipeline_structure")
    result: set[str] = set()
    for stage in pipeline:
        if not isinstance(stage, dict) or len(stage) != 1:
            raise DependencyCoverageError(
                "partial", "unsupported_view_pipeline_structure"
            )
        operator, value = next(iter(stage.items()))
        reference = None
        if operator in {"$lookup", "$graphLookup"}:
            if not isinstance(value, dict):
                raise DependencyCoverageError(
                    "partial", "unsupported_view_pipeline_structure"
                )
            reference = value.get("from")
            if operator == "$lookup" and "pipeline" in value:
                result.update(dependencies(value["pipeline"], depth=depth + 1))
        elif operator == "$unionWith":
            if isinstance(value, str):
                reference = value
            elif isinstance(value, dict):
                reference = value.get("coll")
                if "pipeline" in value:
                    result.update(dependencies(value["pipeline"], depth=depth + 1))
            else:
                raise DependencyCoverageError(
                    "partial", "unsupported_view_pipeline_structure"
                )
        elif operator == "$facet":
            if not isinstance(value, dict):
                raise DependencyCoverageError(
                    "partial", "unsupported_view_pipeline_structure"
                )
            for nested in value.values():
                result.update(dependencies(nested, depth=depth + 1))
        if reference is not None:
            if (
                not isinstance(reference, str)
                or not reference
                or reference.startswith("$")
            ):
                raise DependencyCoverageError(
                    "partial", "unsupported_view_pipeline_namespace"
                )
            result.add(reference)
        if len(result) > 2000:
            raise DependencyCoverageError("partial", "dependency_observation_limit")
    return result


def provider(adapter: "MongoDBMetadataConnector") -> NativeDependencyProvider:
    # Metadata-only source operations retain the same authenticated client and cancellation policy.
    return NativeDependencyProvider(
        capability(),
        lambda identities, cancelled, deadline: read(
            adapter, identities, cancelled, deadline
        ),
    )


def _endpoint(
    adapter: "MongoDBMetadataConnector", database: str, row: Mapping[str, object]
) -> LineageIdentity:
    # Fresh collection UUIDs cannot resolve a recreated name to an older Marketplace identity.
    name = str(row["name"])
    uri = qualified_name(adapter.source, database, name)
    info = row.get("info")
    native = info.get("uuid") if isinstance(info, dict) else None
    token = bytes(native).hex() if isinstance(native, Binary | bytes) else uri
    return LineageIdentity(
        qualified_name=uri, external_id=stable_id(adapter.source, "relation", token)
    )


def read(
    adapter: "MongoDBMetadataConnector", identities, cancelled, deadline
) -> Iterator[LineageObservation]:
    # Read only selected consumers and normalize source identities before shared scope enforcement.
    from time import monotonic

    from app.connectors.mongodb.connector import source_error

    try:
        if not identities:
            return
        selected: dict[str, LineageIdentity] = {}
        database_name = adapter.configuration.database_name or ""
        for identity in identities:
            database, name = identity_parts(identity, "mongodb", adapter.source, 2)
            if database != database_name:
                raise DependencyCoverageError(
                    "unavailable", "invalid_dependency_identity"
                )
            selected[name] = identity
        with (
            adapter._client() as client,
            pymongo.timeout(max(0.001, deadline - monotonic())),
        ):
            database = client[database_name]
            # Enumerate only selected view definitions, never run aggregate/find or recursively discover referenced contents.
            with database.list_collections(
                filter={"type": "view", "name": {"$in": list(selected)}},
                cursor={"batchSize": min(100, len(selected))},
                maxTimeMS=adapter.options.query_timeout_ms,
            ) as cursor:
                views = list(cursor)
            if len(views) != len(selected):
                raise DependencyCoverageError(
                    "unavailable", "dependency_object_unavailable"
                )
            for view in views:
                checkpoint(cancelled, deadline)
                options = view.get("options", {})
                if not isinstance(options, dict) or not isinstance(
                    options.get("viewOn"), str
                ):
                    raise DependencyCoverageError(
                        "partial", "unsupported_view_pipeline_structure"
                    )
                references = {
                    options["viewOn"],
                    *dependencies(options.get("pipeline", [])),
                }
                if len(references) > 2000:
                    raise DependencyCoverageError(
                        "partial", "dependency_observation_limit"
                    )
                # Identity-only lookups keep replacements safe; referenced documents/columns are never traversed or imported.
                with database.list_collections(
                    filter={"name": {"$in": sorted(references)}},
                    cursor={"batchSize": 100},
                    maxTimeMS=adapter.options.query_timeout_ms,
                ) as cursor:
                    sources = {str(row["name"]): row for row in cursor}
                downstream = _endpoint(adapter, database_name, view)
                for name in sorted(references):
                    checkpoint(cancelled, deadline)
                    upstream = (
                        _endpoint(adapter, database_name, sources[name])
                        if name in sources
                        else LineageIdentity(
                            qualified_name=qualified_name(
                                adapter.source, database_name, name
                            )
                        )
                    )
                    yield LineageObservation(
                        upstream=upstream,
                        downstream=downstream,
                        evidence="Native MongoDB declared viewOn/pipeline dependency; pipeline not executed",
                    )
    except PyMongoError as error:
        raise source_error(error) from None

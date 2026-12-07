"""Opt-in read-only final-fixture slices are replayed only through a private HTTP/PG adapter."""

import gzip
import json
import logging
import os
from collections import Counter
from copy import deepcopy
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import cast
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select, text

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.source_systems.scan_schemas import DomainRuleInput, PolicyInput
from app.source_systems.telemetry_store import combine
from app.unity_catalog.connector.mapping import provider_identity
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import apply, draft
from tests.source_systems.test_scan_policy_mysql import pytestmark as pgmark
from tests.source_systems.test_scan_policy_mysql import world as world

REFERENCE = os.getenv("UNITY_FINAL_SLICE_REFERENCE")
pytestmark = [
    pgmark,
    pytest.mark.skipif(
        not REFERENCE,
        reason="explicit retained final-fixture read-only reference required",
    ),
]


def exact(db):
    # Every private-slice row is compared exactly in bounded windows, including semantic timestamps.
    projections = {
        "asset": "(to_jsonb(t)-'last_seen_at'-'assignment_resolved_at')::text",
        "asset_attribute_value": "to_jsonb(t)::text",
        "asset_relationship": "to_jsonb(t)::text",
        "source_discovered_container": "(to_jsonb(t)-'last_seen_at'-'updated_at'-'discovery_run_id')::text",
    }
    output = {}
    for table, projection in projections.items():
        rows, cursor = [], 0
        while True:
            chunk = db.execute(
                text(
                    f"SELECT t.id,{projection} FROM {table} t WHERE t.id>:cursor ORDER BY t.id LIMIT 500"
                ),
                {"cursor": cursor},
            ).all()
            if not chunk:
                break
            rows.extend(value for _, value in chunk)
            cursor = chunk[-1][0]
        output[table] = rows
    return output


def test_final_catalogs_wide_population_manual_edges_and_missing_history(
    world, monkeypatch, tmp_path, caplog
):
    # Provider originals are read once; every synthetic mutation targets only this detached in-memory adapter.
    assert REFERENCE is not None
    caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
    path = Path(REFERENCE)
    original_bytes = path.read_bytes()
    original = json.loads(gzip.decompress(original_bytes))
    prefixes = (
        "banking_",
        "customer_",
        "finance_",
        "workforce_",
        "technology_",
        "international_",
        "life_",
        "nonlife_",
        "reinsurance_",
        "risk_",
    )
    tables = [
        r["metadata"]
        for r in original
        if r["kind"] == "table" and r["metadata"]["catalog_name"].startswith(prefixes)
    ]
    sizes = Counter(t["catalog_name"] for t in tables)
    small, large = (
        min(sizes, key=lambda c: sizes[c]),
        max(sizes, key=lambda c: sizes[c]),
    )
    selected = {small, large}
    rows = deepcopy(
        [
            r
            for r in original
            if (
                r["metadata"]["name"]
                if r["kind"] == "catalog"
                else r["metadata"]["catalog_name"]
            )
            in selected
        ]
    )
    table_rows = [r["metadata"] for r in rows if r["kind"] == "table"]
    widest = max(table_rows, key=lambda t: len(t["columns"]))
    template = deepcopy(widest["columns"][-1])
    for number in range(600):
        # The accepted fixture has at most 15 columns/table; this extra-wide case is explicitly fixture-only.
        column = {
            **template,
            "name": f"isolated_wide_{number}",
            "position": len(widest["columns"]),
        }
        column.pop("column_id", None)
        widest["columns"].append(column)
    for key, value in {
        "SYNC_UNITY_DISCOVERY_MODE": "staged",
        "UNITY_STAGING_COMPARISON_MODE": "verify",
        "UNITY_STAGING_APPLICATION_MODE": "bulk",
        "UNITY_STAGING_APPLICATION_BATCH_SIZE": "500",
        "UNITY_STAGING_COMPARISON_BATCH_SIZE": "500",
        "UNITY_STAGING_APPLICATION_CREATION_COST": "2000",
    }.items():
        monkeypatch.setenv(key, value)
    with provider(world) as remote:
        state = cast(dict[str, object], remote)
        # Exact isolated governance rules never modify Sources 13/14 or expand the accepted public policy.
        world[3].import_lineage = False
        world[0].commit()
        rules = [
            DomainRuleInput(
                name=c,
                kind="catalog",
                pattern=c,
                action="domain",
                domain_id=world[4][i].id,
            )
            for i, c in enumerate((small, large))
        ]
        apply(world, draft(world, PolicyInput(domain_rules=rules)))

        def respond(handler: BaseHTTPRequestHandler):
            # Genuine REST pages preserve native provider IDs, descriptions and field availability from the final manifest.
            parsed = urlsplit(handler.path)
            query = parse_qs(parsed.query)
            collection = parsed.path.rsplit("/", 1)[-1]
            kind = {"catalogs": "catalog", "schemas": "schema", "tables": "table"}.get(
                collection
            )
            if kind is None:
                handler.send_error(404)
                return True
            candidates = [r["metadata"] for r in rows if r["kind"] == kind]
            if kind != "catalog":
                candidates = [
                    r
                    for r in candidates
                    if r["catalog_name"] == query["catalog_name"][0]
                ]
            if kind == "table":
                candidates = [
                    r for r in candidates if r["schema_name"] == query["schema_name"][0]
                ]
            start = int(query.get("page_token", ["0"])[0])
            page: dict[str, object] = {collection: candidates[start : start + 50]}
            if start + 50 < len(candidates):
                page["next_page_token"] = str(start + 50)
            handler.send_response(200)
            handler.end_headers()
            handler.wfile.write(json.dumps(page).encode())
            return True

        state["respond"] = respond
        first = scan(world)
        assert first.status == "succeeded", first.error_code
        db = world[0]
        tables_by_id = sorted(
            [a for a in assets(world) if a.asset_type.code == "table"],
            key=lambda a: a.id,
        )
        assert len(tables_by_id) == sizes[small] + sizes[large]
        steward = tables_by_id[-1]
        steward.description = "Private slice steward annotation"
        relation = db.scalar(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == "data_flow"
            )
        )
        assert relation is not None
        edges = []
        for target in tables_by_id[1:51]:
            edge = AssetRelationship(
                relationship_type_id=relation.id,
                source_asset_id=tables_by_id[0].id,
                target_asset_id=target.id,
                metadata_json={"origin": "manual", "fixture": "dense-slice"},
            )
            db.add(edge)
            edges.append(edge)
        db.commit()
        before = exact(db)
        ids = {a.external_id: a.id for a in assets(world)}
        second = scan(world)
        assert second.status == "succeeded", second.error_code
        assert (
            second.assets_created
            == second.assets_updated
            == second.assets_marked_missing
            == 0
        )
        assert exact(db) == before
        assert {a.external_id: a.id for a in assets(world)} == ids
        # Remove and restore the same detached registration, retaining original IDs, governance and manual edges.
        removed = next(
            r
            for r in rows
            if r["kind"] == "table"
            and r["metadata"]["table_id"] == table_rows[0]["table_id"]
        )
        rows.remove(removed)
        third = scan(world)
        assert third.status == "succeeded" and third.assets_marked_missing > 0, (
            third.error_code
        )
        original_asset = next(
            a
            for a in assets(world)
            if a.external_id
            == provider_identity("object", removed["metadata"]["table_id"])
        )
        retained_id = original_asset.id
        assert original_asset.status == "missing"
        # A repeat missing generation must not lose historical identity or manual relationships.
        fourth = scan(world)
        assert fourth.status == "succeeded" and fourth.assets_marked_missing == 0
        rows.append(removed)
        fifth = scan(world)
        assert fifth.status == "succeeded", fifth.error_code
        db.expire_all()
        assert db.get_one(Asset, retained_id).status == "active"
        assert (
            db.get_one(Asset, steward.id).description
            == "Private slice steward annotation"
        )
        assert all(
            db.get_one(AssetRelationship, edge.id).metadata_json
            == {"origin": "manual", "fixture": "dense-slice"}
            for edge in edges
        )
        assert all(db.get(Asset, identifier) is not None for identifier in ids.values())
        assert {
            a.external_id: a.id for a in assets(world) if a.asset_type.code == "table"
        } == {a.external_id: a.id for a in tables_by_id}
        # Reuse bounded operational aggregates; per-Asset events or an additional telemetry writer are unnecessary.
        telemetry = {}
        for run in (first, second, third, fourth, fifth):
            roles = {}
            for record in caplog.records:
                item = getattr(record, "scan_telemetry", {})
                if item.get("run_id") != run.id:
                    continue
                combine(
                    roles.setdefault(item["role"], {}),
                    {
                        key: item.get(key, {})
                        for key in (
                            "database",
                            "coordination",
                            "application_batches",
                            "resources",
                        )
                    },
                )
            telemetry[str(run.id)] = roles
        (tmp_path / "slice-evidence.json").write_text(
            json.dumps(
                {
                    "small": small,
                    "large": large,
                    "table_counts": dict(sizes),
                    "wide_columns": len(widest["columns"]),
                    "manual_edges": len(edges),
                    "runs": [r.id for r in (first, second, third, fourth, fifth)],
                    "exact_unchanged": True,
                    "missing_restored_id": retained_id,
                    "telemetry": telemetry,
                },
                indent=2,
            )
        )
    assert path.read_bytes() == original_bytes

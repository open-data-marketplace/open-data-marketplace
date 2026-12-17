"""Identity evolution against a disposable HTTP Unity fixture and real isolated PostgreSQL persistence."""

import json
import os
import ssl
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import cast
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from pydantic import TypeAdapter
from sqlalchemy import select

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.comments.models.comment import Comment
from app.connectors.models import DiscoveryEnumeration
from app.data_products.model import DataProduct, DataProductAsset, DataProductFamily
from app.data_quality.model import DataQualityCheck
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.model import SourceSystemConnection, SourceSystemSyncRun
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.sync_service import run_source_system_sync
from app.unity_catalog.connector.mapping import provider_identity, qualified_name
from app.unity_catalog.sync.enumeration_evidence import for_locators
from tests.connectors.unity_catalog.test_unity_catalog_views_mysql import configure
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def item(
    name="first",
    native="A",
    kind="EXTERNAL",
    *,
    catalog="main",
    schema="sales",
    columns=None,
    dependencies=(),
):
    # Fixture objects are genuine HTTP metadata responses; no shared Unity demo asset is touched.
    return dict(
        name=name,
        table_id=native,
        table_type=kind,
        catalog_name=catalog,
        schema_name=schema,
        columns=columns
        if columns is not None
        else [
            dict(name="id", column_id="C", type_name="LONG"),
            dict(name="label", type_name="STRING"),
        ],
        view_dependencies={
            "dependencies": [
                {"table": {"table_full_name": name}} for name in dependencies
            ]
        },
    )


@contextmanager
def provider(world, *, tls: ssl.SSLContext | None = None):
    # Only this newly created fixture server and isolated source connection are changed or cleaned up.
    state = {
        "rows": [
            item(),
            item("report", "B", "VIEW", dependencies=("main.sales.first",)),
        ],
        "requests": [],
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            # Provider fixture traffic never prints SQL, credentials or object payloads.
            pass

        def do_GET(self):
            # Lists are intentionally paginated one object per page, using the actual connector HTTP client.
            # Process tests can hold a disposable provider request while exercising worker recovery.
            before_request = state.get("before_request")
            if callable(before_request):
                before_request(self.path)
            responder = state.get("respond")
            if callable(responder) and responder(self):
                return
            parsed = urlsplit(self.path)
            query = parse_qs(parsed.query)
            state["requests"].append(self.path)
            start = int(query.get("page_token", ["0"])[0])
            collection = parsed.path.rsplit("/", 1)[-1]
            if collection == "catalogs":
                rows = [
                    {"name": c, "id": c + "-catalog"}
                    for c in state.get("catalogs", ("main", "secondary"))
                ]
            elif collection == "schemas":
                catalog = query["catalog_name"][0]
                rows = [
                    {"name": s, "id": catalog + ":" + s} for s in ("sales", "moved")
                ]
            elif collection == "tables":
                rows = [
                    r
                    for r in state["rows"]
                    if r["catalog_name"] == query["catalog_name"][0]
                    and r["schema_name"] == query["schema_name"][0]
                ]
            else:
                requested = unquote(collection)
                rows = [
                    r
                    for r in state["rows"]
                    if ".".join([r["catalog_name"], r["schema_name"], r["name"]])
                    == requested
                ]
                if not rows:
                    self.send_error(404)
                    return
                data = rows[0]
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())
                return
            data: dict[str, object] = {collection: rows[start : start + 1]}
            if start + 1 < len(rows):
                data["next_page_token"] = str(start + 1)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    if tls is not None:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    configure(world, namespace_exclusions=False)
    db, _, _, source, _ = world
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    assert connection
    connection.host, connection.port = (
        ("localhost" if tls else "127.0.0.1"),
        server.server_port,
    )
    db.commit()
    try:
        # This disposable provider owns its namespace; only its actual loopback port certifies absence.
        with patch.dict(
            os.environ,
            {"UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT": str(server.server_port)},
        ):
            yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def scan(world, *, resume_queued=True):
    # The ordinary queue/worker path pins policy/grants and uses real HTTP; no registry or successful response is mocked.
    db, factory, _, source, _ = world
    db.refresh(source)
    run = enqueue_source_sync(source, db)
    db.commit()
    result = run_source_system_sync(run.id, session_factory=factory)
    # Staged scans can return to the queue at a discovery boundary and resume the same run.
    for _ in range(20 if resume_queued else 0):
        if result.status != "queued":
            break
        result = run_source_system_sync(run.id, session_factory=factory)
    db.expire_all()
    return result


def extract_lineage(world):
    # Declared dependencies have their own authorized job; metadata scans never collect them implicitly.
    from app.unity_catalog.lineage.schedule_service import enqueue_lineage

    db, factory, actor, source, _ = world
    run = enqueue_lineage(db, actor, source.id)
    result = run_source_system_sync(run.id, session_factory=factory)
    db.expire_all()
    return result


def assets(world):
    # Lifecycle/history checks include retained identities that normal scope filtering may hide.
    return list(
        world[0].scalars(
            select(Asset)
            .where(Asset.source_system_id == world[3].id)
            .execution_options(include_excluded_assets=True)
        )
    )


def technical_inventory(world):
    # Inventory references the reconciled identity, not an independently matched current locator.
    return {
        row.imported_asset_id: row
        for row in world[0].scalars(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == world[3].id,
                DiscoveredContainer.kind.in_(("table", "view", "column")),
            )
        )
    }


def native(world, key):
    # Provider identity lookup never depends on an object's mutable display name.
    return next(
        a for a in assets(world) if a.external_id == provider_identity("object", key)
    )


@pytest.mark.parametrize(
    "mode,compact", [("legacy", False), ("staged", False), ("staged", True)]
)
def test_unverified_empty_inventory_preserves_retained_assets(
    world, monkeypatch, mode, compact
):
    # A fully paginated but permission-filtered response cannot prove that retained Assets disappeared.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    monkeypatch.setenv("UNITY_STAGING_COMPACT_PROGRESS", str(compact).lower())
    with provider(world) as state:
        assert scan(world).status == "succeeded"
        retained = {asset.id for asset in assets(world)}
        with monkeypatch.context() as limited:
            limited.delenv("UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT")
            state["rows"] = []
            result = scan(world)
        assert result.status == "succeeded"
        assert result.inventory_complete is False
        assert result.error_code is None
        from app.source_systems.progress import read_progress

        progress = read_progress(world[3].id, result.id, world[0], world[2])
        notices = [
            activity
            for activity in progress.activities
            if "not marked as missing" in activity.message
        ]
        assert notices and all(activity.level == "info" for activity in notices)
        assert result.assets_marked_missing == 0
        assert {asset.id for asset in assets(world)} == retained
        assert all(asset.status == "active" for asset in assets(world))


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_browse_only_http_scan_preserves_columns_hidden_by_source_permissions(
    world, monkeypatch, mode
):
    # Both worker paths must import browseable Assets without retiring previously observed, now-hidden Columns.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    with provider(world) as state:

        def require_browse(handler):
            query = parse_qs(urlsplit(handler.path).query)
            if query.get("include_browse") != ["true"]:
                handler.send_error(403)
                return True
            return False

        cast(dict[str, object], state)["respond"] = require_browse
        for row in state["rows"]:
            row["browse_only"] = True
        initial = scan(world)
        # BROWSE results retain positive metadata but cannot establish unfiltered namespace coverage.
        assert initial.status == "succeeded"
        assert initial.inventory_complete is False
        retained = {a.id for a in assets(world)}
        assert any(a.asset_type.code == "column" for a in assets(world))
        for row in state["rows"]:
            row.pop("columns")
            row.pop("view_dependencies")
        restricted = scan(world)
        assert restricted.status == "partially_succeeded"
        assert restricted.error_code == "incomplete_discovery"
        assert restricted.assets_marked_missing == 0
        assert {a.id for a in assets(world)} == retained
        assert all(a.status == "active" for a in assets(world))
        assert state["requests"]
        assert all(
            parse_qs(urlsplit(path).query)["include_browse"] == ["true"]
            for path in state["requests"]
        )


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_denied_scope_preserves_assets_and_imports_browse_and_select_siblings(
    world, monkeypatch, mode
):
    # Lost source permissions cannot retire retained Assets or prevent healthy sibling imports.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    with provider(world) as state:
        assert scan(world).status == "succeeded"
        retained = {a.id for a in assets(world)}
        state["rows"].extend(
            [
                {
                    **item("select_sibling", "select-id", schema="moved"),
                    "browse_only": False,
                },
                {
                    **item("browse_sibling", "browse-id", catalog="secondary"),
                    "browse_only": True,
                },
            ]
        )

        def restrict_sales(handler):
            # Metadata requests still use both authorized paths, but one previously scanned schema is now denied.
            parsed = urlsplit(handler.path)
            query = parse_qs(parsed.query)
            assert query["include_browse"] == ["true"]
            if (
                parsed.path.endswith("/tables")
                and query["catalog_name"] == ["main"]
                and query["schema_name"] == ["sales"]
            ):
                handler.send_error(403)
                return True
            return False

        cast(dict[str, object], state)["respond"] = restrict_sales
        result = scan(world)
        assert result.status == "partially_succeeded"
        assert result.error_code == "incomplete_discovery"
        assert result.assets_marked_missing == 0
        observed = assets(world)
        assert retained <= {a.id for a in observed}
        assert all(a.status == "active" for a in observed)
        assert {"select_sibling", "browse_sibling"} <= {a.name for a in observed}
        # Legacy summaries and compact staged receipts must report the same denied scope.
        locator = qualified_name(world[3].code, "main", "sales")
        db = world[0]
        evidence = for_locators(
            db, db.get_one(SourceSystemSyncRun, result.id), [locator]
        )
        denied = next(item for item in evidence if item.container_identity == locator)
        assert denied.status == "forbidden"
        assert denied.diagnostic == "permission_denied"


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_metastore_enrichment_repeat_and_reused_identity_are_isolated(
    world, monkeypatch, mode
):
    # New provider context may enrich a legacy registration, but can never transfer it across metastores.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    with provider(world) as state:
        first = scan(world)
        assert first.status == "succeeded"
        original = native(world, "A")
        original_id = original.id
        for row in state["rows"]:
            row.update(
                metastore_id="metastore-a",
                data_source_format="DELTA",
                created_at=1700000000000,
                updated_at=1700000001000,
            )
        enriched = scan(world)
        assert enriched.status == "succeeded"
        assert native(world, "A").id == original_id
        properties = native(world, "A").metadata_json["_source_sync"]["properties"]
        assert properties["metastore_id"] == "metastore-a"
        assert properties["provider_updated_at_ms"] == 1700000001000
        repeated = scan(world)
        assert repeated.status == "succeeded"
        assert repeated.assets_updated == repeated.assets_created == 0
        edge_ids = list(world[0].scalars(select(SourceLineageObservation.id)))
        for row in state["rows"]:
            row["metastore_id"] = "metastore-b"
        rejected = scan(world)
        assert rejected.status != "succeeded"
        assert native(world, "A").id == original_id
        assert (
            native(world, "A").metadata_json["_source_sync"]["properties"][
                "metastore_id"
            ]
            == "metastore-a"
        )
        assert list(world[0].scalars(select(SourceLineageObservation.id))) == edge_ids


def govern(world, asset):
    # Real Product links, comments, owner, check, override and manual lineage attach to Marketplace identity.
    db, _, admin, _, domains = world
    family = DataProductFamily()
    db.add(family)
    db.flush()
    asset.product_family_id = family.id
    asset.data_owner_id = admin.id
    asset.data_domain_id = domains[0].id
    product = DataProduct(
        family_id=family.id,
        name="Identity E2E",
        definition="Retained identity",
        type="source-system aligned",
        update_frequency="daily",
        data_product_owner_id=admin.id,
        domain_id=domains[0].id,
        certification_status=False,
    )
    comment = Comment(
        entity_type="data_asset",
        entity_id=asset.id,
        author_id=admin.id,
        body="Retain this discussion on the original identity",
    )
    quality = DataQualityCheck(asset_id=asset.id, name="Retain quality definition")
    db.add_all([product, comment, quality])
    db.flush()
    link = DataProductAsset(data_product_id=product.id, asset_id=asset.id)
    db.add(link)
    db.commit()
    return dict(
        asset_id=asset.id,
        comment_id=comment.id,
        quality_id=quality.id,
        link_id=link.id,
        owner=admin.id,
        domain=domains[0].id,
    )


def assert_governance(world, record):
    # Every independent governance row still targets the same numeric Asset ID after source changes.
    db = world[0]
    asset = db.get_one(Asset, record["asset_id"])
    assert (
        asset.data_owner_id == record["owner"]
        and asset.data_domain_id == record["domain"]
    )
    assert db.get_one(Comment, record["comment_id"]).entity_id == asset.id
    assert db.get_one(DataQualityCheck, record["quality_id"]).asset_id == asset.id
    assert db.get_one(DataProductAsset, record["link_id"]).asset_id == asset.id


def evidence(world):
    # Stable edge and observation identities let the test detect relabelling after name reuse.
    return {
        (e.id, e.upstream_asset_id, e.downstream_asset_id, e.relationship_id)
        for e in world[0].scalars(
            select(SourceLineageObservation).where(
                SourceLineageObservation.source_system_id == world[3].id
            )
        )
    }


def test_same_id_move_rename_governance_lineage_and_repeat(world):
    # A moved/renamed object retains all governance, columns and identity-based lineage; old containment is reconciled.
    with provider(world) as state:
        assert scan(world).status == "succeeded"
        first = native(world, "A")
        receipt = technical_inventory(world)[first.id]
        inventory_id, inventory_identity = receipt.id, receipt.canonical_identity
        retained = govern(world, first)
        prior_evidence = evidence(world)
        columns = {
            a.name: a.id
            for a in assets(world)
            if a.external_qualified_name.startswith(first.external_qualified_name + "/")
        }
        state["rows"][0].update(
            name="renamed", catalog_name="secondary", schema_name="moved"
        )
        state["rows"][1]["view_dependencies"] = {
            "dependencies": [{"table": {"table_full_name": "secondary.moved.renamed"}}]
        }
        result = scan(world)
        assert result.status == "succeeded" and result.assets_created == 0
        updated = native(world, "A")
        assert updated.id == retained[
            "asset_id"
        ] and updated.external_qualified_name == qualified_name(
            world[3].code, "secondary", "moved", "renamed"
        )
        assert_governance(world, retained)
        updated_receipt = technical_inventory(world)[updated.id]
        assert (
            updated_receipt.id == inventory_id
            and updated_receipt.canonical_identity == inventory_identity
            and updated_receipt.qualified_name == updated.external_qualified_name
            and updated_receipt.discovery_run_id == result.id
            and updated_receipt.enumeration_complete
        )
        assert world[0].get_one(
            DiscoveredContainer, updated_receipt.parent_id
        ).qualified_name == qualified_name(world[3].code, "secondary", "moved")
        assert evidence(world) == prior_evidence
        assert {
            a.name: a.id
            for a in assets(world)
            if a.external_qualified_name.startswith(
                updated.external_qualified_name + "/"
            )
        } == columns
        contains = world[0].scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        parents = list(
            world[0].scalars(
                select(AssetRelationship).where(
                    AssetRelationship.relationship_type_id == contains,
                    AssetRelationship.target_asset_id == updated.id,
                )
            )
        )
        assert len(parents) == 1 and parents[
            0
        ].source_asset.external_qualified_name == qualified_name(
            world[3].code, "secondary", "moved"
        )
        ids = {a.id for a in assets(world)}
        repeated = scan(world)
        assert (
            repeated.status == "succeeded"
            and repeated.assets_created == 0
            and repeated.relationships_created == 0
        )
        assert {a.id for a in assets(world)} == ids and evidence(
            world
        ) == prior_evidence


def test_renamed_former_name_replacement_has_no_governance_transfer(world):
    # A new provider ID at an old locator never steals Product, discussion, quality or owner associations.
    with provider(world) as state:
        assert scan(world).status == "succeeded"
        original = native(world, "A")
        retained = govern(world, original)
        state["rows"][0]["name"] = "renamed"
        state["rows"].append(item(native="replacement"))
        state["rows"][1]["view_dependencies"] = {
            "dependencies": [{"table": {"table_full_name": "main.sales.renamed"}}]
        }
        result = scan(world)
        assert result.status == "succeeded" and result.assets_created == 3
        replacement = native(world, "replacement")
        assert replacement.id != retained["asset_id"] and replacement.name == "first"
        assert (
            replacement.data_owner_id is None
            and replacement.data_domain_id is None
            and replacement.product_family_id is None
        )
        assert_governance(world, retained)
        assert native(world, "A").name == "renamed"


def test_deleted_recreated_name_keeps_old_lifecycle_and_lineage_evidence(world):
    # Explicit disappearance separates generations and never relabels older provider observations.
    with provider(world) as state:
        assert scan(world).status == "succeeded"
        assert extract_lineage(world).status == "succeeded"
        old = native(world, "A")
        retained = govern(world, old)
        old_edges = evidence(world)
        state["rows"] = state["rows"][1:]
        gone = scan(world)
        assert gone.assets_marked_missing == 3
        assert native(world, "A").status == "missing"
        state["rows"].append(item(native="new-A"))
        assert scan(world).status == "succeeded"
        assert extract_lineage(world).status == "succeeded"
        assert native(world, "new-A").id != retained["asset_id"]
        assert native(world, "A").status == "missing"
        assert_governance(world, retained)
        assert old_edges.issubset(evidence(world))
        assert len(evidence(world)) == len(old_edges) + 1
        assert scan(world).assets_created == 0


def test_same_id_table_view_evolution_and_new_id_type_replacement(world):
    # Compatible table/view changes retain identity and links; a new ID is always a replacement, regardless of type.
    with provider(world) as state:
        assert scan(world).status == "succeeded"
        retained = govern(world, native(world, "A"))
        before = evidence(world)
        for kind in ("VIEW", "EXTERNAL"):
            state["rows"][0]["table_type"] = kind
            result = scan(world)
            assert result.status == "succeeded" and result.assets_created == 0
            assert native(world, "A").asset_type.code == (
                "view" if kind == "VIEW" else "table"
            )
            assert_governance(world, retained)
            assert evidence(world) == before
        state["rows"][0].update(table_id="new-A", table_type="VIEW")
        assert scan(world).status == "succeeded"
        assert native(world, "new-A").id != retained["asset_id"]
        assert native(world, "A").status == "missing"
        assert_governance(world, retained)


def test_columns_native_ids_and_name_only_rename_strategy(world):
    # Stable column IDs survive renames; a name-only rename creates a fresh column without moving discussions.
    with provider(world) as state:
        assert scan(world).status == "succeeded"
        columns = {
            a.name: a
            for a in assets(world)
            if a.asset_type.code == "column" and "/first/" in a.external_qualified_name
        }
        old_native_id, old_label_id = columns["id"].id, columns["label"].id
        before = technical_inventory(world)
        native_inventory_id = before[old_native_id].id
        label_inventory_id = before[old_label_id].id
        comment = Comment(
            entity_type="data_asset",
            entity_id=old_label_id,
            author_id=world[2].id,
            body="Do not move to a renamed name-only column",
        )
        world[0].add(comment)
        world[0].commit()
        state["rows"][0]["columns"] = [
            dict(name="identifier", column_id="C", type_name="LONG"),
            dict(name="title", type_name="STRING"),
        ]
        result = scan(world)
        assert (
            result.status == "succeeded"
            and result.assets_created == 1
            and result.assets_marked_missing == 1
        )
        columns = {
            a.name: a
            for a in assets(world)
            if a.asset_type.code == "column" and "/first/" in a.external_qualified_name
        }
        assert (
            columns["identifier"].id == old_native_id
            and columns["title"].id != old_label_id
        )
        assert (
            columns["label"].status == "missing"
            and world[0].get_one(Comment, comment.id).entity_id == old_label_id
        )
        after = technical_inventory(world)
        assert after[old_native_id].id == native_inventory_id
        assert after[old_native_id].name == "identifier"
        assert after[columns["title"].id].id != label_inventory_id
        assert after[old_label_id].diagnostics == {
            "state": "missing",
            "run_id": result.id,
        }
        assert scan(world).assets_created == 0


def test_identical_names_distinct_namespaces_and_ambiguous_provider_claims(world):
    # Separate catalog/schema locators and case-sensitive IDs remain distinct; contradictory stable claims are held.
    with provider(world) as state:
        state["rows"].extend(
            [
                item(native="a", schema="moved"),
                item(native="other-A", catalog="secondary"),
            ]
        )
        assert scan(world).status == "succeeded"
        assert len({native(world, key).id for key in ("A", "a", "other-A")}) == 3
        original = native(world, "A")
        old_name, old_id = original.external_qualified_name, original.id
        state["rows"].append(item(name="contradiction", native="A", schema="moved"))
        result = scan(world)
        assert (
            result.status == "partially_succeeded" and result.assets_marked_missing == 0
        )
        assert (
            native(world, "A").id == old_id
            and native(world, "A").external_qualified_name == old_name
        )
        scopes = TypeAdapter(list[DiscoveryEnumeration]).validate_python(
            (result.scope_json or {}).get("enumerations")
        )
        assert any(e.diagnostic == "ambiguous_identity" for e in scopes)


@pytest.mark.parametrize("collision", [False, True, "case_variant"])
def test_manual_assets_are_never_adopted_even_at_identical_names_or_tokens(
    world, collision
):
    # Manual metadata is independent; even a forged canonical token blocks import rather than granting adoption.
    with provider(world):
        db = world[0]
        from app.assets.model import AssetType

        table_type = db.scalar(select(AssetType.id).where(AssetType.code == "table"))
        manual = Asset(
            asset_type_id=table_type,
            source_system_id=world[3].id,
            name="first",
            external_qualified_name=qualified_name(
                world[3].code, "main", "sales", "first"
            ),
            external_id=(
                provider_identity("object", "A").upper()
                if collision == "case_variant"
                else provider_identity("object", "A")
            )
            if collision
            else None,
            origin="manual",
        )
        db.add(manual)
        db.commit()
        manual_id = manual.id
        result = scan(world)
        db.refresh(manual)
        assert (
            manual.id == manual_id
            and manual.origin == "manual"
            and manual.last_seen_at is None
        )
        if collision:
            assert (
                result.status == "failed"
                and result.error_code == "ConnectorIdentityError"
            )
        else:
            assert result.status == "succeeded" and native(world, "A").id != manual_id


def test_name_only_generations_do_not_inherit_deleted_parent_or_column_governance(
    world,
):
    # Without provider IDs, continuity is locator-based only until an observed disappearance; recreation gets new generations.
    with provider(world) as state:
        state["rows"][0]["table_id"] = None
        assert scan(world).status == "succeeded"
        first = next(
            a
            for a in assets(world)
            if a.asset_type.code == "table" and a.name == "first"
        )
        retained = govern(world, first)
        columns = {
            a.id
            for a in assets(world)
            if a.external_qualified_name.startswith(first.external_qualified_name + "/")
        }
        assert scan(world).assets_created == 0
        removed = state["rows"].pop(0)
        assert scan(world).assets_marked_missing == 3
        state["rows"].append(removed)
        result = scan(world)
        assert result.status == "succeeded" and result.assets_created == 3
        current = next(
            a
            for a in assets(world)
            if a.asset_type.code == "table"
            and a.name == "first"
            and a.status != "missing"
        )
        assert current.id != retained["asset_id"]
        assert_governance(world, retained)
        current_columns = {
            a.id
            for a in assets(world)
            if a.external_qualified_name.startswith(
                current.external_qualified_name + "/"
            )
            and a.status != "missing"
        }
        assert columns.isdisjoint(current_columns)
        rows = technical_inventory(world)
        previous, recreated = rows[retained["asset_id"]], rows[current.id]
        assert previous.id != recreated.id
        assert previous.canonical_identity != recreated.canonical_identity
        assert recreated.external_id == current.external_id
        assert recreated.discovery_run_id == result.id
        assert recreated.enumeration_complete and not previous.enumeration_complete
        assert scan(world).assets_created == 0


def test_lost_id_and_duplicate_locator_are_reported_without_adoption(world):
    # A previously stable ID cannot be downgraded into a locator assertion, and contradictory locators are not merged.
    with provider(world) as state:
        assert scan(world).status == "succeeded"
        original = native(world, "A")
        old_id, old_name = original.id, original.external_qualified_name
        state["rows"][0]["table_id"] = None
        failed = scan(world)
        assert (
            failed.status == "failed" and failed.error_code == "ConnectorIdentityError"
        )
        assert native(world, "A").id == old_id and native(world, "A").status == "active"
        state["rows"][0]["table_id"] = "A"
        state["rows"].append(item(native="contradictory"))
        partial = scan(world)
        assert (
            partial.status == "partially_succeeded"
            and partial.assets_created == 0
            and partial.assets_marked_missing == 0
        )
        assert native(world, "A").external_qualified_name == old_name


def test_legacy_provider_and_parent_column_tokens_upgrade_only_with_identity_proof(
    world,
):
    # Upgrading the old token format preserves numeric IDs only with retained native assertions and verified containment.
    from hashlib import sha256

    with provider(world) as state:
        state["rows"][0]["columns"] = [dict(name="id", type_name="LONG")]
        assert scan(world).status == "succeeded"
        original = native(world, "A")
        retained = govern(world, original)
        child = next(
            a
            for a in assets(world)
            if a.external_qualified_name == original.external_qualified_name + "/id"
        )
        child_id = child.id
        original.external_id = "A"
        child.external_id = sha256(b"A\0id").hexdigest()
        for asset in (original, child):
            metadata = dict(asset.metadata_json)
            owner = dict(metadata["_source_sync"])
            owner.pop("identity_base", None)
            metadata["_source_sync"] = owner
            asset.metadata_json = metadata
        world[0].commit()
        result = scan(world)
        assert result.status == "succeeded" and result.assets_created == 0
        assert native(world, "A").id == retained["asset_id"]
        assert next(
            a for a in assets(world) if a.id == child_id
        ).external_id.startswith("uc:column:name:")
        assert_governance(world, retained)


def test_identity_based_lineage_ignores_stale_locator_and_preserves_manual_evidence(
    world,
):
    # Explicit endpoint IDs follow a rename even after the old name belongs to a replacement.
    with provider(world) as state:
        assert scan(world).status == "succeeded"
        assert extract_lineage(world).status == "succeeded"
        db, _, _, source, _ = world
        first, report = native(world, "A"), native(world, "B")
        edge = db.scalar(
            select(AssetRelationship)
            .join(AssetRelationshipType)
            .where(
                AssetRelationshipType.code == "data_flow",
                AssetRelationship.source_asset_id == first.id,
                AssetRelationship.target_asset_id == report.id,
            )
        )
        assert edge
        edge.metadata_json = {
            "origin": "manual",
            "description": "Independent manual evidence",
        }
        edge_id, first_id, report_id = edge.id, first.id, report.id
        source.lineage_configuration = {
            "provider": "fixture_file",
            "fixture": {
                "version": 1,
                "provider_id": "identity_e2e",
                "complete": True,
                "observations": [
                    {
                        "upstream": {
                            "qualified_name": first.external_qualified_name,
                            "external_id": first.external_id,
                        },
                        "downstream": {
                            "qualified_name": report.external_qualified_name,
                            "external_id": report.external_id,
                        },
                    }
                ],
            },
        }
        db.commit()
        assert scan(world).status == "succeeded"
        assert extract_lineage(world).status == "succeeded"
        before = evidence(world)
        state["rows"][0]["name"] = "renamed"
        state["rows"].append(item(native="replacement"))
        metadata = scan(world)
        assert metadata.lineage_result is None
        result = extract_lineage(world)
        assert (
            result.status == "succeeded"
            and result.lineage_result
            and result.lineage_result.relationships_created == 0
        )
        assert evidence(world) == before
        assert db.get_one(AssetRelationship, edge_id).metadata_json == {
            "origin": "manual",
            "description": "Independent manual evidence",
        }
        replacement_id = native(world, "replacement").id
        file_rows = list(
            db.scalars(
                select(SourceLineageObservation).where(
                    SourceLineageObservation.source_system_id == source.id,
                    SourceLineageObservation.provider == "fixture_file:identity_e2e",
                )
            )
        )
        assert (
            len(file_rows) == 1
            and file_rows[0].upstream_asset_id == first_id
            and file_rows[0].downstream_asset_id == report_id
        )
        assert file_rows[0].upstream_asset_id != replacement_id
        assert scan(world).assets_created == 0


@pytest.mark.parametrize("compatible", [False, True])
def test_type_evolution_preserves_compatible_custom_values_and_holds_incompatible(
    world, compatible
):
    # A source kind change never discards curated type-bound values merely to satisfy the new metamodel.
    from app.assets.model import AssetAttributeType, AssetAttributeValue, AssetType

    with provider(world) as state:
        assert scan(world).status == "succeeded"
        db = world[0]
        first = native(world, "A")
        first_id = first.id
        table_definition = AssetAttributeType(
            asset_type_id=first.asset_type_id,
            code="identity_annotation_" + str(compatible).lower(),
            name="Identity annotation",
            data_type="string",
        )
        db.add(table_definition)
        if compatible:
            view_id = db.scalar(select(AssetType.id).where(AssetType.code == "view"))
            db.add(
                AssetAttributeType(
                    asset_type_id=view_id,
                    code="identity_annotation_" + str(compatible).lower(),
                    name="Identity annotation",
                    data_type="string",
                )
            )
        db.flush()
        value = AssetAttributeValue(
            asset_id=first.id,
            asset_type_id=first.asset_type_id,
            attribute_type_id=table_definition.id,
            data_type="string",
            value_string="Retain this curated value",
            position=0,
        )
        db.add(value)
        db.commit()
        value_id = value.id
        state["rows"][0]["table_type"] = "VIEW"
        result = scan(world)
        assert result.status == ("succeeded" if compatible else "failed")
        if not compatible:
            assert result.error_code == "ConnectorTypeEvolutionError"
        retained = db.get_one(AssetAttributeValue, value_id)
        assert (
            retained.asset_id == first_id
            and retained.value_string == "Retain this curated value"
        )
        assert native(world, "A").asset_type.code == ("view" if compatible else "table")


def test_type_evolution_holds_invalid_custom_governance_relationship(world):
    # Custom type-pair constraints remain authoritative; an incompatible evolution cannot remove a governance edge.
    from app.assets.model import AssetRelationshipTypeConstraint

    with provider(world) as state:
        assert scan(world).status == "succeeded"
        db = world[0]
        first, report = native(world, "A"), native(world, "B")
        relationship_type = AssetRelationshipType(
            code="identity_governance",
            name="Identity governance",
            constraints=[
                AssetRelationshipTypeConstraint(
                    source_asset_type_id=first.asset_type_id,
                    target_asset_type_id=report.asset_type_id,
                )
            ],
        )
        db.add(relationship_type)
        db.flush()
        edge = AssetRelationship(
            relationship_type_id=relationship_type.id,
            source_asset_id=first.id,
            target_asset_id=report.id,
            metadata_json={"origin": "manual"},
        )
        db.add(edge)
        db.commit()
        edge_id, first_id = edge.id, first.id
        state["rows"][0]["table_type"] = "VIEW"
        result = scan(world)
        assert (
            result.status == "failed"
            and result.error_code == "ConnectorTypeEvolutionError"
        )
        assert (
            native(world, "A").id == first_id
            and native(world, "A").asset_type.code == "table"
        )
        assert db.get_one(AssetRelationship, edge_id).source_asset_id == first_id


def test_explicit_id_cannot_cross_provider_namespace(world):
    # A matching token does not authorize a reference claiming another connector namespace.
    with provider(world):
        assert scan(world).status == "succeeded"
        db, _, _, source, _ = world
        first, report = native(world, "A"), native(world, "B")
        source.lineage_configuration = {
            "provider": "fixture_file",
            "fixture": {
                "version": 1,
                "provider_id": "wrong_namespace",
                "complete": True,
                "observations": [
                    {
                        "upstream": {
                            "qualified_name": first.external_qualified_name.replace(
                                "unity_catalog://", "mysql://"
                            ),
                            "external_id": first.external_id,
                        },
                        "downstream": {
                            "qualified_name": report.external_qualified_name,
                            "external_id": report.external_id,
                        },
                    }
                ],
            },
        }
        db.commit()
        metadata = scan(world)
        assert metadata.lineage_result is None
        result = extract_lineage(world)
        assert (
            result.lineage_result
            and result.lineage_result.unresolved_endpoints == 1
            and result.lineage_result.relationships_created == 0
        )
        assert not list(
            db.scalars(
                select(SourceLineageObservation).where(
                    SourceLineageObservation.source_system_id == source.id,
                    SourceLineageObservation.provider == "fixture_file:wrong_namespace",
                )
            )
        )

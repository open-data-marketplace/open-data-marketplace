"""Verify remote Files API traversal and confined OSS shared-directory discovery."""

import json
from pathlib import Path
from typing import cast
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.assets.model import AssetRelationship, AssetRelationshipType
from app.connectors.errors import ConnectorDiscoveryError, ConnectorPermissionError
from app.core.credentials import encrypt_password
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.model import SourceSystemConnection
from app.unity_catalog.connector.volumes import PAGE_SIZE, local_directory_page
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    provider,
    scan,
)
from tests.core.test_outbound_tls import make_test_tls_context
from tests.source_systems.test_scan_policy_mysql import (
    pytestmark as requires_test_database,
)
from tests.source_systems.test_scan_policy_mysql import world as world


@requires_test_database
@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_paginated_volume_scan_preserves_relations_and_nested_contains(
    world, monkeypatch, mode, tmp_path
):
    # Use the real HTTP client and scan worker for both durable and legacy discovery.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    entries: dict[
        tuple[str, str | None], tuple[list[dict[str, object]], str | None] | None
    ] = {
        ("first", None): (
            [{"name": "root.txt", "is_directory": False}],
            "1",
        ),
        ("first", "1"): ([{"name": "raw", "is_directory": True}], None),
        ("raw", None): ([{"name": "daily", "is_directory": True}], None),
        ("daily", None): (
            [{"name": "data.csv", "is_directory": False, "file_size": 16}],
            None,
        ),
    }

    def respond(handler):
        # One volume intentionally shares its name with an existing physical table.
        uri = urlsplit(handler.path)
        query = parse_qs(uri.query)
        page = query.get("page_token", [None])[0]
        if uri.path.endswith("/unity-catalog/volumes"):
            rows = (
                [{"name": "first", "volume_id": "volume-id"}]
                if (
                    query["catalog_name"] == ["main"]
                    and query["schema_name"] == ["sales"]
                )
                else []
            )
            payload = {"volumes": rows}
        elif uri.path.startswith("/api/2.0/fs/directories/Volumes/main/sales/first"):
            entry = entries[(uri.path.rsplit("/", 1)[-1], page)]
            if entry is None:
                handler.send_error(403)
                return True
            rows, token = entry
            payload = {"contents": rows, "next_page_token": token}
        else:
            return False
        handler.send_response(200)
        handler.end_headers()
        handler.wfile.write(json.dumps(payload).encode())
        return True

    monkeypatch.setattr(
        "app.core.outbound_http.CA_BUNDLE_PATH", tmp_path / "bundle.pem"
    )
    tls, root = make_test_tls_context(tmp_path)
    monkeypatch.setenv("EXTRA_CA_CERTS", str(root))
    with provider(world, tls=tls) as state:
        # An authenticated workspace connection selects the Files API even on the test loopback server.
        db, _, _, source, _ = world
        connection = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == source.id
            )
        )
        assert connection is not None
        connection.connection_options_json = {
            "protocol": "https",
            "authentication": "bearer",
            "include_volumes": True,
        }
        connection.ssl_mode = None
        connection.encrypted_password = encrypt_password(SecretStr("fixture"))
        db.commit()
        cast(dict[str, object], state)["respond"] = respond
        # Bearer-authenticated listings remain visibility-limited even when every fixture request succeeds.
        assert scan(world).status == "succeeded"
        observed = {
            item.id: (item.asset_type.code, item.name) for item in assets(world)
        }
        assert set(observed.values()) >= {
            ("catalog", "main"),
            ("schema", "sales"),
            ("table", "first"),
            ("column", "id"),
            ("view", "report"),
            ("volume", "first"),
            ("directory", "raw"),
            ("directory", "daily"),
            ("file", "root.txt"),
            ("file", "data.csv"),
        }
        edges = {
            (observed[edge.source_asset_id], observed[edge.target_asset_id])
            for edge in world[0].scalars(
                select(AssetRelationship)
                .join(AssetRelationshipType)
                .where(
                    AssetRelationship.source_asset_id.in_(observed),
                    AssetRelationshipType.code == "contains",
                )
            )
        }
        assert edges >= {
            (("schema", "sales"), ("volume", "first")),
            (("volume", "first"), ("file", "root.txt")),
            (("volume", "first"), ("directory", "raw")),
            (("directory", "raw"), ("directory", "daily")),
            (("directory", "daily"), ("file", "data.csv")),
            (("schema", "sales"), ("table", "first")),
            (("schema", "sales"), ("view", "report")),
            (("table", "first"), ("column", "id")),
            (("view", "report"), ("column", "id")),
        }
        # Browsing the authorized source uses the same physical asset identities.
        db, _, admin, source, _ = world
        monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
        monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: admin)
        client = TestClient(app)
        by_identity = {value: asset_id for asset_id, value in observed.items()}
        for kind, expected in (("volume", 1), ("directory", 2), ("file", 2)):
            reply = client.get(
                f"/source-systems/{source.id}/assets",
                params={"asset_type_codes": kind},
            )
            assert reply.status_code == 200
            assert reply.json()["total"] == expected
            assert {item["asset_type_code"] for item in reply.json()["items"]} == {kind}
        file_reply = client.get(
            f"/source-systems/{source.id}/assets",
            params={
                "asset_type_codes": "file",
                "container_id": by_identity[("directory", "raw")],
            },
        )
        assert file_reply.status_code == 200
        assert [
            (
                item["name"],
                item["metadata_json"]["_source_sync"]["properties"]["file_size"],
            )
            for item in file_reply.json()["items"]
        ] == [
            ("data.csv", 16),
        ]

        again = scan(world)
        assert again.status == "succeeded"
        assert again.assets_created == again.assets_updated == 0
        assert {item.id for item in assets(world)} == observed.keys()

        # Denied or permission-filtered subtree listings retain files until absence is authoritative.
        entries[("daily", None)] = None
        assert scan(world).status == "partially_succeeded"
        assert (
            next(item for item in assets(world) if item.name == "data.csv").status
            == "active"
        )
        entries[("daily", None)] = ([], None)
        # Bearer-authenticated listings remain visibility-limited even when every fixture request succeeds.
        assert scan(world).status == "succeeded"
        assert (
            next(item for item in assets(world) if item.name == "data.csv").status
            == "active"
        )


def test_local_directory_pages_are_bounded_and_do_not_follow_symlinks(tmp_path: Path):
    # A local registration can enumerate only regular entries inside a dedicated shared root.
    root = tmp_path / "shared"
    volume = root / "volume"
    volume.mkdir(parents=True)
    outside = tmp_path / "private"
    outside.mkdir()
    (volume / "symlink").symlink_to(outside, target_is_directory=True)
    (volume / "sub").mkdir()
    for number in range(PAGE_SIZE):
        (volume / f"file-{number:03}.txt").touch()

    rows, token = local_directory_page(root, volume.as_uri(), (), None)
    assert len(rows) == PAGE_SIZE
    assert token == f"file-{PAGE_SIZE - 1:03}.txt"
    assert local_directory_page(root, volume.as_uri(), (), token) == (
        [{"name": "sub", "is_directory": True}],
        None,
    )
    assert local_directory_page(root, volume.as_uri(), ("sub",), None) == ([], None)
    with pytest.raises(ConnectorPermissionError):
        local_directory_page(root, outside.as_uri(), (), None)
    with pytest.raises(ConnectorDiscoveryError):
        local_directory_page(root, volume.as_uri(), ("symlink",), None)

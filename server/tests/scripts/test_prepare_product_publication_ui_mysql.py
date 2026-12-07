"""The reusable publication script generates real evidence and preserves existing catalog records."""

import shutil
import stat
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import func, select

from app.assets.history_service import stage_existing
from app.assets.model import Asset
from app.audit.service import set_audit_actor
from app.core.database.session import SessionLocal, engine
from app.data_products import detail_service, publication_service, service
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.data_products.odps_validation import parse_declaration, validate_profile
from app.data_products.publication_schemas import (
    PublicationRequest,
    UiPublicationRequest,
)
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.users.model import User
from scripts import prepare_product_publication_ui as fixtures

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an explicitly configured isolated PostgreSQL *_test database",
)


def test_real_service_fixtures_preserve_catalog_and_reuse_original_manifest() -> None:
    # The operator-provisioned schema is migrated through Alembic; this test never creates, drops or resets a database.
    directory = (
        fixtures.SERVER.parent
        / "test-results"
        / f"publication-script-mysql-{uuid4().hex}"
    )
    directory.mkdir(parents=True, mode=0o700)
    path = directory / "manifest.json"
    try:
        with SessionLocal() as db:
            existing_ids = set(db.scalars(select(DataProduct.id)))
        manifest = fixtures.prepare(engine.url.database or "", path)
        original = path.read_bytes()
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        products, users, assets = (
            manifest["products"],
            manifest["users"],
            manifest["assets"],
        )
        assert (
            isinstance(products, dict)
            and isinstance(users, dict)
            and isinstance(assets, dict)
        )
        assert all(isinstance(identity, int) for identity in products.values())
        with SessionLocal() as db:
            assert set(db.scalars(select(DataProduct.id))) == existing_ids | set(
                products.values()
            )
            creator_login, publisher_login = users["creator"], users["publisher"]
            assert isinstance(creator_login, dict) and isinstance(publisher_login, dict)
            creator = db.scalar(
                select(User).where(User.username == creator_login["username"])
            )
            publisher = db.scalar(
                select(User).where(User.username == publisher_login["username"])
            )
            assert (
                creator is not None
                and publisher is not None
                and creator.id != publisher.id
            )
            steward_id, successor_id = products["steward_v1"], products["steward_v2"]
            unpublished_id, engineering_id = (
                products["unpublished"],
                products["engineering"],
            )
            assert isinstance(steward_id, int) and isinstance(successor_id, int)
            assert isinstance(unpublished_id, int) and isinstance(engineering_id, int)
            # Synthetic Published Products receive exactly the same immutable membership protection.
            shared_table_id = assets["shared_table"]
            assert isinstance(shared_table_id, int)
            with pytest.raises(HTTPException) as removal:
                service.unlink_asset(steward_id, shared_table_id, db, publisher)
            assert removal.value.status_code == 409
            assert (
                TypeAdapter(dict[str, JsonValue]).validate_python(removal.value.detail)[
                    "code"
                ]
                == "published_product_asset_removal_forbidden"
            )
            detail = detail_service.publication_detail(steward_id, db, publisher)
            assert (
                detail.creation_actor is not None
                and detail.creation_actor.id == creator.id
            )
            assert (
                detail.current_release is not None
                and detail.current_release.publisher is not None
            )
            assert detail.current_release.publisher.id == publisher.id
            working = detail_service.publication_detail(unpublished_id, db, publisher)
            assert (
                working.creation_actor is not None
                and working.creation_actor.id == creator.id
            )
            assert working.current_release is None
            assert db.get_one(DataProduct, unpublished_id).status == "build"
            versions = list(
                db.scalars(
                    select(DataProductRelease.version)
                    .where(DataProductRelease.data_product_id == steward_id)
                    .order_by(DataProductRelease.id)
                )
            )
            assert versions == ["1.0.0", "1.0.1", "1.1.0"]
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(DataProductAsset)
                    .where(DataProductAsset.asset_id == assets["shared_table"])
                )
                == 2
            )
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(DataProductAsset)
                    .where(DataProductAsset.asset_id == assets["v1_only_table"])
                )
                == 1
            )
            # Only successor majors share tables; physical columns never become direct Product memberships.
            memberships = list(
                db.scalars(
                    select(DataProductAsset).where(
                        DataProductAsset.data_product_id.in_(products.values())
                    )
                )
            )
            assert len(memberships) == 4
            assert all(link.asset.asset_type.code == "table" for link in memberships)
            products_by_asset: dict[int, set[int]] = {}
            for link in memberships:
                products_by_asset.setdefault(link.asset_id, set()).add(
                    link.data_product_id
                )
            assert {
                asset_id: ids
                for asset_id, ids in products_by_asset.items()
                if len(ids) > 1
            } == {shared_table_id: {steward_id, successor_id}}
            contract = db.get(DataUseContract, manifest["contract_id"])
            assert contract is not None and contract.current_revision_id is not None
            assert list(
                db.scalars(
                    select(DataUseContractDataProduct.data_product_id).where(
                        DataUseContractDataProduct.data_use_contract_id == contract.id
                    )
                )
            ) == [steward_id]
            successor = db.get(DataProduct, successor_id)
            assert (
                successor is not None
                and successor.predecessor_id == steward_id
                and successor.ownership_acknowledged
            )
            original_yaml = detail_service.release_yaml(
                engineering_id, "1.0.0", db, publisher
            )
            assert original_yaml.yaml_text == manifest["original_yaml"]
            assert not original_yaml.generated and "\r\n" in (
                original_yaml.yaml_text or ""
            )
            # Every published major resolves validated immutable YAML and honest seed provenance.
            releases_before = list(db.scalars(select(DataProductRelease)))
            evidence_before = [
                (
                    release.id,
                    release.version,
                    release.declaration,
                    release.original_submitted_yaml,
                )
                for release in releases_before
            ]
            for product_id in products.values():
                product = db.get_one(DataProduct, product_id)
                releases = [
                    release
                    for release in releases_before
                    if release.data_product_id == product.id
                ]
                if product.status != "published":
                    assert not releases and product.current_published_version is None
                    continue
                current = product.current_published_release
                assert current is not None
                rendered = detail_service.release_yaml(
                    product.id, current.version, db, publisher
                )
                assert rendered.yaml_text
                document = parse_declaration(rendered.yaml_text)
                validate_profile(
                    publication_service.extension(document.get("customProperties")),
                    "root",
                    "/customProperties",
                )
                ports = document["outputPorts"]
                assert isinstance(ports, list)
                for port in ports:
                    assert isinstance(port, dict)
                    validate_profile(
                        publication_service.extension(port.get("customProperties")),
                        "port",
                        "/outputPorts",
                    )
                validation = publication_service.validate_publication(
                    PublicationRequest(
                        declaration=rendered.yaml_text,
                        data_product_id=product.id,
                    ),
                    db,
                    publisher,
                )
                assert validation.existing_release_id == current.id
                assert validation.resolved_owner.id == product.data_product_owner_id
                assert all(
                    output.qualified_name for output in validation.resolved_outputs
                )
            engineering = db.get_one(DataProduct, engineering_id)
            assert engineering.publication_method == "programmatic"
            release = engineering.current_published_release
            assert release is not None and release.channel == "api"
            assert release.source_pipeline == "scripts.prepare_product_publication_ui"
            assert release.source_run and release.source_run.startswith(
                "publication-ui-"
            )
            assert release.source_repository is None and release.source_commit is None
            # Missing table identity rejects a new publication without changing its immutable predecessor.
            table = db.get_one(Asset, assets["engineering_table"])
            set_audit_actor(db, publisher)
            stage_existing(db, table)
            table.external_qualified_name = None
            db.flush()
            with pytest.raises(HTTPException):
                publication_service.validate_ui_publication(
                    engineering.id,
                    UiPublicationRequest(
                        version="1.0.1",
                        expected_current_version="1.0.0",
                    ),
                    db,
                    publisher,
                )
            db.rollback()
            # Reuse must also reject legacy non-table memberships rather than accepting surviving IDs.
            db.add(
                DataProductAsset(
                    data_product_id=unpublished_id,
                    asset_id=assets["engineering_column"],
                    family_id=db.get_one(DataProduct, unpublished_id).family_id,
                )
            )
            db.flush()
            with pytest.raises(RuntimeError, match="non-table Asset memberships"):
                fixtures.verify_existing_manifest(db, manifest)
            db.rollback()
        # Original manifest bytes and all existing IDs survive repeat execution; caller state is never overwritten.
        # Boolean comparisons keep credentials out of assertion diagnostics if reuse ever regresses.
        reused_unchanged = fixtures.prepare(engine.url.database or "", path) == manifest
        bytes_unchanged = path.read_bytes() == original
        assert reused_unchanged and bytes_unchanged
        with SessionLocal() as db:
            assert [
                (
                    release.id,
                    release.version,
                    release.declaration,
                    release.original_submitted_yaml,
                )
                for release in db.scalars(select(DataProductRelease))
            ] == evidence_before
    finally:
        shutil.rmtree(directory)

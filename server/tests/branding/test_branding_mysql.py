"""Atomic profile saves and staged asset lifecycle against isolated PostgreSQL."""

import asyncio
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from azure.core.exceptions import ResourceNotFoundError, ServiceRequestError
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.audit.context import AuditContext
from app.audit.service import set_audit_context
from app.branding import storage
from app.branding.model import BrandingAsset
from app.branding.router import preview, public_asset
from app.branding.schemas import BrandingUpdate
from app.branding.service import (
    cleanup_staged,
    discard_asset,
    public_profile,
    update_profile,
    upload,
)
from app.core.database.session import engine
from app.users.model import User
from tests.branding.test_branding import image_bytes

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)


@pytest.mark.parametrize("backend", ["local", "azure"])
def test_baseline_profile_and_activation_conflict_lifecycle(
    migration_catalogue, catalogue_routing, tmp_path: Path, monkeypatch, backend: str
):
    # A fixture-owned schema and temporary files keep destructive probes away from application data.
    isolated, _config = migration_catalogue
    monkeypatch.setenv("BRANDING_STORAGE", backend)
    monkeypatch.setenv("BRANDING_STORAGE_DIR", str(tmp_path))
    blobs: dict[str, bytes] = {}
    if backend == "azure":
        # Exercise Blob SDK calls without a live account and keep all registry operations real.
        monkeypatch.setenv(
            "BRANDING_AZURE_ACCOUNT_URL", "https://shared.blob.core.windows.net"
        )
        monkeypatch.setenv("BRANDING_AZURE_CONTAINER", "marketplace-branding")
        container = MagicMock()
        client = MagicMock()
        client.return_value.__enter__.return_value.get_container_client.return_value = (
            container
        )
        monkeypatch.setattr(storage, "BlobServiceClient", client)
        monkeypatch.setattr(storage, "DefaultAzureCredential", MagicMock())

        def put(key: str, data: bytes, **options: object) -> None:
            # A generated key creates a new immutable PNG.
            assert options["overwrite"] is False
            assert key not in blobs
            blobs[key] = data

        def download(key: str, **_options: object) -> MagicMock:
            # The SDK reports deleted blobs as missing.
            if key not in blobs:
                raise ResourceNotFoundError()
            return MagicMock(chunks=lambda: iter([blobs[key]]))

        container.upload_blob.side_effect = put
        container.download_blob.side_effect = download
        container.delete_blob.side_effect = lambda key, **_: blobs.pop(key)
        container.get_blob_client.side_effect = lambda key: MagicMock(
            exists=lambda **_: key in blobs
        )
    assert inspect(isolated).get_columns("branding_profile")[-1]["name"] == "updated_at"
    with catalogue_routing(migration_catalogue), Session(isolated) as db:
        set_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        actor = User(
            username="branding_admin",
            password="unused",
            email="test@example.test",
            role="admin",
        )
        db.add(actor)
        db.commit()
        assert public_profile(db).revision == 0
        identifier = upload(db, actor, "logo", image_bytes())
        asset = db.get(BrandingAsset, identifier)
        assert asset is not None and asset.activated_at is None
        assert public_profile(db).logo is None
        with pytest.raises(HTTPException) as private:
            public_asset(identifier, db)
        assert private.value.status_code == 404
        if backend == "azure":
            draft = preview(identifier, db, actor)
            assert isinstance(draft, StreamingResponse) and draft.background is not None
            assert draft.headers["cache-control"] == "no-store"

            background = draft.background

            async def body() -> bytes:
                # Read the same response iterator used by the HTTP server.
                data = b"".join(
                    [
                        chunk
                        async for chunk in draft.body_iterator
                        if isinstance(chunk, bytes)
                    ]
                )
                await background()
                return data

            assert asyncio.run(body()) == blobs[f"logos/{identifier}.png"]
        saved = update_profile(
            db,
            actor,
            BrandingUpdate(
                revision=0, logo=identifier, preset="teal", organization_name="Acme"
            ),
        )
        assert saved.revision == 1 and saved.logo == identifier
        response = public_asset(identifier, db)
        assert response.media_type == "image/png"
        assert "immutable" in response.headers["cache-control"]
        asset = db.get(BrandingAsset, identifier)
        assert asset is not None and asset.activated_at is not None
        with pytest.raises(HTTPException) as conflict:
            update_profile(db, actor, BrandingUpdate(revision=0, preset="blue"))
        assert conflict.value.status_code == 409
        db.rollback()
        assert public_profile(db).preset == "teal"
        with pytest.raises(HTTPException):
            discard_asset(db, actor, identifier)
        db.rollback()
        staged = upload(db, actor, "hero", image_bytes())
        discard_asset(db, actor, staged)
        assert db.get(BrandingAsset, staged) is None

        # The scheduled purge deletes abandoned drafts and keeps saved image URLs usable.
        expired = upload(db, actor, "favicon", image_bytes())
        draft_asset = db.get(BrandingAsset, expired)
        assert draft_asset is not None
        draft_asset.created_at -= timedelta(days=2)
        db.commit()
        cleanup_staged(db)
        db.commit()
        assert db.get(BrandingAsset, expired) is None
        if backend == "local":
            assert not (tmp_path / "favicons" / f"{expired}.png").exists()

        with pytest.raises(HTTPException):
            update_profile(db, actor, BrandingUpdate(revision=1, hero="f" * 32))
        db.rollback()
        assert public_profile(db).revision == 1
        update_profile(db, actor, BrandingUpdate(revision=1))
        assert public_profile(db).logo is None
        if backend == "local":
            assert (tmp_path / "logos" / f"{identifier}.png").exists()
        else:
            assert set(blobs) == {f"logos/{identifier}.png"}
            assert not list(tmp_path.iterdir())
            client.return_value.__enter__.return_value.get_container_client.assert_called_with(
                "marketplace-branding"
            )
            blobs.clear()
            with pytest.raises(HTTPException) as missing:
                public_asset(identifier, db)
            assert missing.value.status_code == 404
            container.download_blob.side_effect = ServiceRequestError(
                "sensitive detail"
            )
            with pytest.raises(HTTPException) as unavailable:
                public_asset(identifier, db)
            assert unavailable.value.status_code == 503
            assert (
                unavailable.value.detail
                == "Branding storage is temporarily unavailable"
            )

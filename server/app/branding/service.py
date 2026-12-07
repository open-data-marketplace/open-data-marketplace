"""Validated staging, atomic activation and public projection of installation branding."""

import logging
import warnings
from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import uuid4

from azure.core.exceptions import AzureError
from azure.storage.blob import ContainerClient
from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.events import AuditEvent, AuditSubject
from app.audit.writer import write_audit_event
from app.branding import storage
from app.branding.model import BrandingAsset, BrandingProfile
from app.branding.schemas import BrandingPublic, BrandingUpdate, BrandingValues
from app.branding.storage import FOLDERS
from app.branding.storage import asset_path as asset_path
from app.external_agents.service import require_admin
from app.users.model import User

MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 20_000_000
logger = logging.getLogger(__name__)


def public_profile(db: Session) -> BrandingPublic:
    # Explicit schema projection keeps updater metadata and runtime paths private.
    profile = db.get(BrandingProfile, 1)
    return BrandingPublic.model_validate(
        {
            **(profile.values if profile else {}),
            "revision": profile.revision if profile else 0,
        }
    )


def audit(db: Session, actor: User, operation: str, description: str) -> None:
    # Settings events use the administrator as subject and a stable configuration object identity.
    write_audit_event(
        db,
        AuditEvent(
            category="operational",
            operation="update",
            subjects=(AuditSubject("user", str(actor.id), "primary"),),
            description=description,
            object_type="branding",
            object_id=operation,
        ),
        actor=actor,
    )


def update_profile(db: Session, actor: User, data: BrandingUpdate) -> BrandingPublic:
    require_admin(actor)
    # Lock the seeded singleton so comparing revisions and activating assets share one transaction.
    profile = db.scalar(
        select(BrandingProfile).where(BrandingProfile.id == 1).with_for_update()
    )
    if profile is None:
        raise HTTPException(
            503, "Branding configuration is unavailable; check database migrations"
        )
    if data.revision != profile.revision:
        raise HTTPException(
            409,
            "Branding changed in another session. Reload settings before saving your edits.",
        )
    now = datetime.now(UTC).replace(tzinfo=None)
    # Check all selected images against the active storage backend.
    with storage.asset_container() as container:
        for kind in FOLDERS:
            identifier = getattr(data, kind)
            if identifier is None:
                continue
            asset = db.scalar(
                select(BrandingAsset)
                .where(BrandingAsset.id == identifier)
                .with_for_update()
            )
            if (
                asset is None
                or asset.kind != kind
                or not storage.exists(container, identifier, kind)
            ):
                raise HTTPException(
                    422,
                    f"The selected {kind} is unavailable. Upload it again or restore the original.",
                )
            asset.activated_at = now
    before = BrandingValues.model_validate(profile.values).model_dump()
    values = data.model_dump(exclude={"revision"})
    changed = [key for key in values if before[key] != values[key]]
    profile.values = values
    profile.revision += 1
    profile.updated_by = actor.id
    audit(
        db,
        actor,
        "profile",
        f"Updated installation branding revision {profile.revision}; changed: {', '.join(changed) or 'none'}. Assets activated: {data.logo or 'baseline'}, {data.hero or 'baseline'}, {data.favicon or 'baseline'}.",
    )
    db.commit()
    return public_profile(db)


def decode_image(content: bytes, kind: str) -> bytes:
    # Re-encoding decoded pixels strips metadata, appended content and all active image formats.
    if kind not in FOLDERS or len(content) > MAX_BYTES:
        raise HTTPException(413, "Choose an image smaller than 8 MiB")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(content)) as image:
                if image.format not in {"PNG", "JPEG", "WEBP"}:
                    raise HTTPException(
                        422,
                        "Use PNG, JPEG or WebP. SVG and animated formats are not supported.",
                    )
                width, height = image.size
                ceiling = 512 if kind == "favicon" else 8192
                if (
                    min(width, height) < 16
                    or max(width, height) > ceiling
                    or width * height > MAX_PIXELS
                    or getattr(image, "n_frames", 1) != 1
                ):
                    raise HTTPException(
                        422,
                        f"Use a static image at least 16 px, at most {ceiling} px per side and 20 million pixels.",
                    )
                image.load()
                output = BytesIO()
                image.convert("RGBA").save(output, format="PNG")
                return output.getvalue()
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise HTTPException(
            422,
            "Image could not be decoded. Use a valid PNG, JPEG or WebP; SVG is not supported.",
        ) from None


def cleanup_staged(db: Session) -> None:
    # The scheduled cleanup follows the same backend as uploads.
    with storage.asset_container() as container:
        _cleanup_staged(db, container)


def _cleanup_staged(db: Session, container: ContainerClient | None) -> None:
    # Only expired, never-activated registry entries are eligible; saved/replaced assets remain available.
    cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)
    staging = storage.storage_root() / "staging"
    if container is None and staging.is_dir():
        # Interrupted writes never have a registry entry and can be removed after the same grace period.
        for temporary in staging.glob("*.tmp"):
            if (
                temporary.is_file()
                and temporary.stat().st_mtime < cutoff.replace(tzinfo=UTC).timestamp()
            ):
                temporary.unlink(missing_ok=True)
    expired = db.scalars(
        select(BrandingAsset)
        .where(BrandingAsset.activated_at.is_(None), BrandingAsset.created_at < cutoff)
        .with_for_update()
    ).all()
    for asset in expired:
        storage.delete(container, asset.id, asset.kind)
        db.delete(asset)


def upload(db: Session, actor: User, kind: str, content: bytes) -> str:
    require_admin(actor)
    pixels = decode_image(content, kind)
    identifier = uuid4().hex
    with storage.asset_container() as container:
        _cleanup_staged(db, container)
        storage.write(container, identifier, kind, pixels)
        try:
            # The asset stays private until a subsequent profile save activates it.
            db.add(BrandingAsset(id=identifier, kind=kind))
            audit(
                db,
                actor,
                identifier,
                f"Staged {kind} branding asset {identifier}; active branding unchanged.",
            )
            db.commit()
        except Exception:
            db.rollback()
            try:
                storage.delete(container, identifier, kind)
            except (AzureError, HTTPException, OSError):
                logger.exception(
                    "Could not remove unregistered branding asset %s", identifier
                )
            raise
    return identifier


def discard_asset(db: Session, actor: User, identifier: str) -> None:
    require_admin(actor)
    # Never delete activated files: another browser may still reference their versioned URL.
    asset = db.scalar(
        select(BrandingAsset).where(BrandingAsset.id == identifier).with_for_update()
    )
    if asset is None:
        raise HTTPException(404, "Branding asset not found")
    if asset.activated_at is not None:
        raise HTTPException(
            409,
            "Saved assets are retained. Restore the original in Settings and save to replace them.",
        )
    with storage.asset_container() as container:
        storage.delete(container, asset.id, asset.kind)
    db.delete(asset)
    audit(db, actor, identifier, f"Discarded staged branding asset {identifier}.")
    db.commit()

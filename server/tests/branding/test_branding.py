"""Branding contracts and decoded-image security independent of a live database."""

from io import BytesIO
from typing import cast

import pytest
from fastapi import HTTPException
from PIL import Image
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.branding.model import BrandingProfile
from app.branding.schemas import BrandingPublic, BrandingUpdate, BrandingValues
from app.branding.service import (
    asset_path,
    decode_image,
    public_profile,
    update_profile,
    upload,
)
from app.users.model import User


def image_bytes(size=(32, 32), format="PNG"):
    # Small real rasters exercise decoded content rather than trusting MIME or filename.
    stream = BytesIO()
    Image.new("RGB", size, "blue").save(stream, format=format)
    return stream.getvalue()


def test_baseline_and_public_contract():
    # Public responses describe rendering only, never storage paths or updater identities.
    baseline = BrandingPublic()
    assert baseline.preset == "blue"
    assert baseline.organization_name == "Your organization"
    assert baseline.headline == "Discover trusted data"
    assert "updated_by" not in baseline.model_dump()
    assert "storage" not in str(baseline.model_dump())


def test_saved_profile_preserves_explicit_labels():
    # Saved branding is intentional configuration, even when its text matches a former bundled default.
    values = BrandingValues(
        application_name="Marketplace",
        browser_title="Marketplace",
        logo_alt="Data Marketplace",
        preset="blue",
        hero="a" * 32,
    ).model_dump()
    profile = BrandingProfile(id=1, revision=3, values=values)

    class ProfileSession:
        # Public reads expose this saved profile without accessing assets or modifying its values.
        def get(self, *_args):
            return profile

    result = public_profile(cast(Session, ProfileSession()))
    assert result.model_dump(exclude={"revision"}) == values
    assert result.revision == 3
    assert profile.values == values


@pytest.mark.parametrize(
    "change",
    [
        {"preset": "unknown"},
        {"overlay": 81},
        {"focal_x": -1},
        {"logo": "../../secret"},
        {"organization_name": "  "},
        {"css": "body{}"},
        {"focal_y": 2.5},
        {"schema_version": 2},
    ],
)
def test_reject_invalid_configuration(change):
    # Branding supports bounded plain fields and no arbitrary HTML/CSS configuration surface.
    with pytest.raises(ValidationError):
        BrandingValues.model_validate(change)


@pytest.mark.parametrize(
    "payload",
    [b"<svg onload='alert(1)'/>", b"not an image", b"x" * (8 * 1024 * 1024 + 1)],
)
def test_reject_unsafe_uploads(payload):
    with pytest.raises(HTTPException):
        decode_image(payload, "logo")


def test_reencode_and_dimension_limits():
    # Appended active content is stripped when accepted pixels are re-encoded.
    safe = decode_image(image_bytes(format="JPEG") + b"<script>bad</script>", "hero")
    assert safe.startswith(b"\x89PNG")
    assert b"script" not in safe
    with pytest.raises(HTTPException):
        decode_image(image_bytes((513, 32)), "favicon")
    with pytest.raises(HTTPException):
        decode_image(image_bytes((8, 32)), "logo")


@pytest.mark.parametrize(
    "identifier", ["../secret", "/etc/passwd", "a" * 33, "a.png", ""]
)
def test_paths_never_accept_user_filenames(identifier):
    with pytest.raises(HTTPException) as error:
        asset_path(identifier, "logo")
    assert error.value.status_code == 404


def test_reader_cannot_write_before_database_or_file_access():
    # Direct service entry points enforce the same administrator requirement as HTTP routes.
    reader = User(id=8, role="guest")
    with pytest.raises(HTTPException) as error:
        update_profile(cast(Session, None), reader, BrandingUpdate(revision=0))
    assert error.value.status_code == 403
    with pytest.raises(HTTPException) as error:
        upload(cast(Session, None), reader, "logo", b"unsafe")
    assert error.value.status_code == 403


def test_http_admin_routes_reject_reader_and_public_omits_metadata():
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.main import app

    # HTTP dependency overrides leave no real database access or authentication bypass after this test.
    class ProfileSession:
        def get(self, *_args):
            return None

    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: ProfileSession()
    app.dependency_overrides[get_current_user] = lambda: User(id=8, role="guest")
    try:
        with TestClient(app) as client:
            response = client.get("/branding/public")
            assert response.status_code == 200
            assert response.json() == BrandingPublic().model_dump()
            assert response.headers["cache-control"] == "no-store"
            assert client.get("/admin/branding").status_code == 403
            assert (
                client.put(
                    "/admin/branding",
                    json={"revision": 0},
                    headers={"X-Marketplace-CSRF": "1"},
                ).status_code
                == 403
            )
            assert (
                client.post(
                    "/admin/branding/assets/logo",
                    files={"file": ("attack.svg", b"<svg/>")},
                    headers={"X-Marketplace-CSRF": "1"},
                ).status_code
                == 403
            )
            assert (
                client.delete(
                    "/admin/branding/assets/" + "a" * 32,
                    headers={"X-Marketplace-CSRF": "1"},
                ).status_code
                == 403
            )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_frontend_fallback_is_generated_from_the_deployment_baseline():
    import json
    from pathlib import Path

    # Offline startup and server reset must describe the same original deployment.
    fallback = (
        Path(__file__).resolve().parents[3]
        / "client/src/services/generated/branding_defaults.json"
    )
    assert json.loads(fallback.read_text()) == BrandingValues().model_dump()

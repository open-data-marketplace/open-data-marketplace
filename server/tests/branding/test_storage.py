"""Configuration contracts for installation branding storage."""

from pathlib import Path

import pytest

from app.branding import storage


@pytest.mark.parametrize("value", [None, "", " "])
def test_blank_settings_use_default_local_directory(monkeypatch, value):
    # Missing and blank deployment settings keep branding on the local backend.
    for name in ("BRANDING_STORAGE", "BRANDING_STORAGE_DIR"):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)

    with storage.asset_container() as container:
        assert container is None
    assert (
        storage.storage_root()
        == Path(storage.__file__).resolve().parents[2] / "var/branding"
    )


def test_invalid_backend_is_rejected(monkeypatch):
    # A deployment typo must not silently write assets to another location.
    monkeypatch.setenv("BRANDING_STORAGE", "azurre")
    with (
        pytest.raises(RuntimeError, match="BRANDING_STORAGE"),
        storage.asset_container(),
    ):
        pytest.fail("Invalid storage backend was accepted")

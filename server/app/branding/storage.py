"""Private storage for validated installation branding images."""

import os
import re
import ssl
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from azure.core.exceptions import AzureError, ResourceNotFoundError
from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient, ContainerClient, ContentSettings
from fastapi import HTTPException

from app.core.environment import environment_value
from app.core.outbound_http import CA_BUNDLE_PATH, outbound_tls_verification

FOLDERS = {"logo": "logos", "hero": "heroes", "favicon": "favicons"}


def storage_root() -> Path:
    # Preserve the development default and existing persistent volume configuration.
    default = Path(__file__).resolve().parents[2] / "var" / "branding"
    return (
        Path(environment_value("BRANDING_STORAGE_DIR", str(default)))
        .expanduser()
        .resolve()
    )


def asset_key(identifier: str, kind: str) -> str:
    # Registered assets use the same opaque names on disk and in Blob Storage.
    if not re.fullmatch(r"[a-f0-9]{32}", identifier) or kind not in FOLDERS:
        raise HTTPException(404, "Branding asset not found")
    return f"{FOLDERS[kind]}/{identifier}.png"


def asset_path(identifier: str, kind: str) -> Path:
    # Keep local reads and writes inside the configured branding volume.
    key = asset_key(identifier, kind)
    root = storage_root()
    path = root / key
    if path.resolve() != path or not path.is_relative_to(root):
        raise HTTPException(404, "Branding asset not found")
    return path


@contextmanager
def asset_container() -> Iterator[ContainerClient | None]:
    # Only explicit Azure selection uses a private container and managed identity.
    backend = environment_value("BRANDING_STORAGE", "local").strip()
    if backend == "local":
        yield None
        return
    if backend != "azure":
        raise RuntimeError("Invalid BRANDING_STORAGE: expected local or azure")

    account_url = environment_value("BRANDING_AZURE_ACCOUNT_URL").strip()
    try:
        url = urlsplit(account_url)
        valid_url = (
            url.scheme == "https"
            and bool(url.hostname)
            and url.username is None
            and url.password is None
            and url.port in (None, 443)
            and url.path in ("", "/")
            and not url.query
            and not url.fragment
        )
    except ValueError:
        valid_url = False
    if not valid_url:
        raise RuntimeError(
            "Invalid BRANDING_AZURE_ACCOUNT_URL: expected an HTTPS Blob account URL"
        )
    container = environment_value("BRANDING_AZURE_CONTAINER").strip()
    if (
        not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", container)
        or "--" in container
    ):
        raise RuntimeError(
            "Invalid BRANDING_AZURE_CONTAINER: expected a valid container name"
        )

    # Use the same enterprise trust and credential chain as Data Issue evidence.
    verification = outbound_tls_verification()
    connection_verify = (
        str(CA_BUNDLE_PATH)
        if isinstance(verification, ssl.SSLContext)
        else verification
    )
    try:
        with (
            DefaultAzureCredential(
                managed_identity_client_id=environment_value(
                    "BRANDING_AZURE_CLIENT_ID"
                ).strip()
                or None,
                exclude_interactive_browser_credential=True,
                connection_verify=connection_verify,
                connection_timeout=10,
                read_timeout=30,
            ) as credential,
            BlobServiceClient(
                account_url.rstrip("/"),
                credential=credential,
                connection_verify=connection_verify,
                connection_timeout=10,
                read_timeout=30,
                retry_total=2,
            ) as client,
        ):
            yield client.get_container_client(container)
    except AzureError as error:
        raise HTTPException(
            503, "Branding storage is temporarily unavailable"
        ) from error


def exists(container: ContainerClient | None, identifier: str, kind: str) -> bool:
    # A profile can activate only assets present in the selected backend.
    if container is None:
        return asset_path(identifier, kind).is_file()
    return container.get_blob_client(asset_key(identifier, kind)).exists(timeout=30)


def write(
    container: ContainerClient | None, identifier: str, kind: str, pixels: bytes
) -> None:
    # Publish complete PNGs in one storage operation before adding the registry entry.
    if container is not None:
        container.upload_blob(
            asset_key(identifier, kind),
            pixels,
            overwrite=False,
            content_settings=ContentSettings(content_type="image/png"),
            timeout=30,
        )
        return

    destination = asset_path(identifier, kind)
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = storage_root() / "staging"
    staging.mkdir(parents=True, exist_ok=True)
    temporary = staging / f"{identifier}.tmp"
    try:
        with temporary.open("xb") as stream:
            stream.write(pixels)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def delete(container: ContainerClient | None, identifier: str, kind: str) -> None:
    # Missing files count as deleted so an interrupted discard can be retried.
    if container is None:
        asset_path(identifier, kind).unlink(missing_ok=True)
        return
    try:
        container.delete_blob(asset_key(identifier, kind), timeout=30)
    except ResourceNotFoundError:
        pass

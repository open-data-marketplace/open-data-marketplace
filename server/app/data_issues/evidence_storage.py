"""Deployment configuration and private Azure access for Data Issue evidence."""

import re
import ssl
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from azure.core.exceptions import AzureError
from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient, ContainerClient

from app.core.environment import environment_value
from app.core.outbound_http import CA_BUNDLE_PATH, outbound_tls_verification


@dataclass(frozen=True)
class EvidenceStorageSettings:
    backend: Literal["local", "azure"]
    account_url: str = ""
    container: str = ""
    prefix: str = "data-issues/"
    client_id: str | None = None


def evidence_storage_settings() -> EvidenceStorageSettings:
    # Keep local development unchanged; a misspelled backend must never redirect evidence.
    backend = environment_value("DATA_ISSUE_EVIDENCE_STORAGE", "local").strip()
    if backend == "local":
        return EvidenceStorageSettings(backend="local")
    if backend != "azure":
        raise RuntimeError(
            "Invalid DATA_ISSUE_EVIDENCE_STORAGE: expected local or azure"
        )
    account_url = environment_value("DATA_ISSUE_EVIDENCE_AZURE_ACCOUNT_URL").strip()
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
            "Invalid DATA_ISSUE_EVIDENCE_AZURE_ACCOUNT_URL: "
            "expected an HTTPS Blob account URL without credentials, path or query"
        )
    container = environment_value("DATA_ISSUE_EVIDENCE_AZURE_CONTAINER").strip()
    if (
        re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", container) is None
        or "--" in container
    ):
        raise RuntimeError(
            "Invalid DATA_ISSUE_EVIDENCE_AZURE_CONTAINER: "
            "expected a valid Azure container name"
        )
    prefix = (
        environment_value("DATA_ISSUE_EVIDENCE_AZURE_PREFIX", "data-issues/")
        .strip()
        .strip("/")
    )
    if (
        any(part in ("", ".", "..") for part in prefix.split("/"))
        or re.fullmatch(r"[A-Za-z0-9/_-]+", prefix) is None
    ):
        raise RuntimeError(
            "Invalid DATA_ISSUE_EVIDENCE_AZURE_PREFIX: "
            "expected slash-separated letters, digits, underscores or hyphens"
        )
    client_id = environment_value("DATA_ISSUE_EVIDENCE_AZURE_CLIENT_ID").strip() or None
    return EvidenceStorageSettings(
        backend="azure",
        account_url=account_url.rstrip("/"),
        container=container,
        prefix=prefix + "/",
        client_id=client_id,
    )


@contextmanager
def azure_container(settings: EvidenceStorageSettings) -> Iterator[ContainerClient]:
    # Honor the application's enterprise CA bundle for identity and storage requests alike.
    verification = outbound_tls_verification()
    connection_verify = (
        str(CA_BUNDLE_PATH)
        if isinstance(verification, ssl.SSLContext)
        else verification
    )
    try:
        # Azure uses managed identity; local testing can use an existing Azure CLI login.
        with (
            DefaultAzureCredential(
                managed_identity_client_id=settings.client_id,
                exclude_interactive_browser_credential=True,
                connection_verify=connection_verify,
                connection_timeout=10,
                read_timeout=30,
            ) as credential,
            BlobServiceClient(
                settings.account_url,
                credential=credential,
                connection_verify=connection_verify,
                connection_timeout=10,
                read_timeout=30,
                retry_total=2,
            ) as client,
        ):
            yield client.get_container_client(settings.container)
    except AzureError as error:
        # Existing upload routes already translate filesystem failures to a safe 503 response.
        raise OSError("Azure evidence storage operation failed") from error

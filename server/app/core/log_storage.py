"""Persist the same sanitized records sent to the Marketplace console."""

import atexit
import os
import re
import ssl
import sys
from datetime import UTC, datetime
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Thread, current_thread
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient

from app.core.environment import environment_value
from app.core.outbound_http import CA_BUNDLE_PATH, outbound_tls_verification


def report_storage_failure() -> None:
    # Keep storage diagnostics out of the storage pipeline and omit sensitive SDK details.
    if sys.__stderr__ is not None:
        sys.__stderr__.write(
            "Marketplace could not persist operational logs; see stdout.\n"
        )


class LocalLogStorage:
    def __init__(self) -> None:
        # Keep logs from independent processes in distinct files.
        self.directory = Path(
            environment_value(
                "LOGGING_DIRECTORY",
                str(Path(__file__).resolve().parents[2] / "var" / "logging"),
            )
        ).expanduser()
        self.instance = uuid4().hex

    def write(self, line: str) -> None:
        # Group a process's logs by UTC day so each completed day can be collected separately.
        day = datetime.now(UTC).date()
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = self.directory / f"{day}-{os.getpid()}-{self.instance}.log"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, mode=0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as output:
            output.write(line)


class AzureLogStorage:
    def __init__(self) -> None:
        # Validate the destination before accepting records for delivery.
        account = environment_value("LOGGING_AZURE_ACCOUNT_URL").strip()
        try:
            url = urlsplit(account)
            valid_account = (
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
            valid_account = False
        if not valid_account:
            raise RuntimeError(
                "LOGGING_AZURE_ACCOUNT_URL must be an HTTPS Blob account URL"
            )
        self.account = account.rstrip("/")
        self.container = environment_value("LOGGING_AZURE_CONTAINER", "logging").strip()
        if (
            not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", self.container)
            or "--" in self.container
        ):
            raise RuntimeError(
                "LOGGING_AZURE_CONTAINER must be a valid Azure container name"
            )
        self.client_id = environment_value("LOGGING_AZURE_CLIENT_ID").strip() or None
        # Bound the backlog so a stalled storage account cannot grow API memory indefinitely.
        self.queue: Queue[str | None] = Queue(maxsize=2048)
        self.thread = Thread(
            target=self._upload, name="marketplace-log-storage", daemon=True
        )
        self.thread.start()
        atexit.register(self._shutdown)

    def write(self, line: str) -> None:
        # Azure SDK diagnostics can still go to stdout without triggering more uploads.
        if current_thread() is not self.thread:
            self.queue.put_nowait(line)

    def _shutdown(self) -> None:
        # Give pending uploads a bounded opportunity to finish on normal process exit.
        try:
            self.queue.put(None, timeout=1)
        except Full:
            report_storage_failure()
        self.thread.join(timeout=5)
        if self.thread.is_alive():
            report_storage_failure()

    def _upload(self) -> None:
        # Reuse the runtime identity and honor the same enterprise CA bundle as other Azure integrations.
        try:
            verification = outbound_tls_verification()
            verify = (
                str(CA_BUNDLE_PATH)
                if isinstance(verification, ssl.SSLContext)
                else verification
            )
            with (
                DefaultAzureCredential(
                    managed_identity_client_id=self.client_id,
                    exclude_interactive_browser_credential=True,
                    connection_verify=verify,
                    connection_timeout=3,
                    read_timeout=3,
                ) as credential,
                BlobServiceClient(
                    self.account,
                    credential=credential,
                    connection_verify=verify,
                    connection_timeout=3,
                    read_timeout=3,
                    retry_total=1,
                ) as client,
            ):
                container = client.get_container_client(self.container)
                # Write one uniquely named blob per batch so replicas never overwrite one another.
                while (first := self.queue.get()) is not None:
                    batch = [first]
                    deadline = monotonic() + 1
                    closing = False
                    while (
                        len(batch) < 100 and (remaining := deadline - monotonic()) > 0
                    ):
                        try:
                            line = self.queue.get(timeout=remaining)
                        except Empty:
                            break
                        if line is None:
                            closing = True
                            break
                        batch.append(line)
                    now = datetime.now(UTC)
                    key = f"{now:%Y/%m/%d}/{now:%H%M%S%f}-{uuid4().hex}.log"
                    try:
                        container.upload_blob(
                            key, "".join(batch).encode("utf-8"), overwrite=False
                        )
                    except Exception:
                        report_storage_failure()
                    if closing:
                        return
        except Exception:
            report_storage_failure()


def log_storage() -> LocalLogStorage | AzureLogStorage:
    # Default to private local files and require explicit opt-in for Azure delivery.
    backend = environment_value("LOGGING_STORAGE", "local").strip()
    if backend == "local":
        return LocalLogStorage()
    if backend == "azure":
        return AzureLogStorage()
    raise RuntimeError("LOGGING_STORAGE must be local or azure")

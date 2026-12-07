"""Retain supporting evidence outside the database and outside the public web root."""

import logging
import os
import re
from collections.abc import Iterator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import SpooledTemporaryFile
from urllib.parse import quote
from uuid import uuid4

from azure.core.exceptions import AzureError, ResourceExistsError, ResourceNotFoundError
from azure.storage.blob import ContentSettings
from fastapi import HTTPException, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

from app.core.environment import environment_value
from app.data_issues.evidence_storage import (
    azure_container,
    evidence_storage_settings,
)
from app.data_issues.image_evidence import IMAGE_TYPES, image_extension, validate_image
from app.data_issues.spreadsheet_evidence import (
    SPREADSHEET_TYPES,
    spreadsheet_extension,
    validate_spreadsheet,
)

logger = logging.getLogger(__name__)
MAX_FILES = 5
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 20 * 1024 * 1024
MEDIA_TYPES = {
    ".pdf": "application/pdf",
    **SPREADSHEET_TYPES,
    **IMAGE_TYPES,
}


@dataclass(frozen=True)
class Attachment:
    key: str
    filename: str
    media_type: str
    size_bytes: int


def directory() -> Path:
    # Deployments can mount a durable private volume; development uses an ignored server folder.
    configured = environment_value("DATA_ISSUE_EVIDENCE_DIRECTORY")
    return (
        Path(configured).expanduser().resolve()
        if configured
        else Path(__file__).resolve().parents[2] / "var" / "data-issue-evidence"
    )


def attachment_path(key: str) -> Path:
    # Only server-generated opaque keys can address the private evidence directory.
    if re.fullmatch(r"[0-9a-f]{32}", key) is None:
        raise HTTPException(404, "Evidence file is unavailable")
    return directory() / key


def download_file(key: str, filename: str | None, media_type: str | None) -> Response:
    # The route checks issue visibility before any storage access; opaque keys remain private.
    path = attachment_path(key)
    # Older evidence without a stored filename must still download as an attachment.
    filename = filename or "evidence"
    headers = {
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }
    settings = evidence_storage_settings()
    extension = spreadsheet_extension(filename, media_type)
    image_suffix = image_extension(filename, media_type)
    if settings.backend == "local":
        if not path.is_file():
            raise HTTPException(404, "Evidence file is unavailable")
        if extension is None and image_suffix is None:
            return FileResponse(
                path,
                filename=filename,
                media_type=media_type or "application/octet-stream",
                headers=headers,
            )
    # Validate the same bounded snapshot that will be served, including previously retained files.
    spool = SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b")
    try:
        with ExitStack() as stack:
            try:
                if settings.backend == "local":
                    try:
                        source = stack.enter_context(path.open("rb"))
                    except FileNotFoundError:
                        raise HTTPException(
                            404, "Evidence file is unavailable"
                        ) from None
                    chunks = iter(lambda: source.read(64 * 1024), b"")
                else:
                    container = stack.enter_context(azure_container(settings))
                    chunks = container.download_blob(
                        settings.prefix + key, timeout=30
                    ).chunks()
                size = 0
                for chunk in chunks:
                    size += len(chunk)
                    if size > MAX_FILE_BYTES:
                        raise OSError("Stored evidence exceeds the file size limit")
                    spool.write(chunk)
            except ResourceNotFoundError:
                raise HTTPException(404, "Evidence file is unavailable") from None
        spool.seek(0)
        if extension is not None:
            validate_spreadsheet(spool, extension, downloading=True)
        if image_suffix is not None:
            validate_image(spool, image_suffix)
    except (OSError, HTTPException) as error:
        spool.close()
        if isinstance(error, HTTPException):
            raise
        logger.exception("Could not retrieve Data Issue supporting evidence")
        raise HTTPException(503, "Supporting evidence could not be retrieved") from None
    except BaseException:
        spool.close()
        raise
    headers["Content-Length"] = str(size)
    headers["Content-Disposition"] = (
        f"attachment; filename*=utf-8''{quote(filename, safe='')}"
    )

    def response_chunks() -> Iterator[bytes]:
        # Serve bounded chunks without retaining the full attachment in application memory.
        try:
            while chunk := spool.read(64 * 1024):
                yield chunk
        finally:
            spool.close()

    return StreamingResponse(
        response_chunks(),
        media_type=media_type or "application/octet-stream",
        headers=headers,
        background=BackgroundTask(spool.close),
    )


@contextmanager
def store_files(files: Sequence[UploadFile]) -> Iterator[list[Attachment]]:
    # Uncommitted files are removed if validation, writing or the database transaction fails.
    if len(files) > MAX_FILES:
        raise HTTPException(422, "Choose at most 5 supporting evidence files")
    created: list[Path] = []
    uploaded: list[str] = []
    attachments: list[Attachment] = []
    total = 0
    settings = evidence_storage_settings()
    with ExitStack() as stack:
        container = (
            stack.enter_context(azure_container(settings))
            if settings.backend == "azure" and files
            else None
        )
        try:
            for upload in files:
                filename = upload.filename or ""
                extension = Path(filename).suffix.lower()
                if (
                    not filename
                    or len(filename) > 255
                    or any(
                        character in filename
                        for character in ("/", "\\", "\0", "\r", "\n")
                    )
                    or extension not in MEDIA_TYPES
                ):
                    raise HTTPException(
                        422,
                        "Choose PDF, XLSX, CSV, PNG or JPG files with a valid filename. Legacy XLS is unsupported.",
                    )
                key = uuid4().hex
                path = attachment_path(key)
                if container is None:
                    directory().mkdir(parents=True, exist_ok=True, mode=0o700)
                size = 0
                with (
                    path.open("x+b")
                    if container is None
                    else SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b")
                ) as destination:
                    if container is None:
                        created.append(path)
                        path.chmod(0o600)
                    while chunk := upload.file.read(64 * 1024):
                        size += len(chunk)
                        total += len(chunk)
                        if size > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
                            raise HTTPException(
                                413, "Evidence limit: 10 MB per file and 20 MB in total"
                            )
                        destination.write(chunk)
                    if size == 0:
                        raise HTTPException(
                            422, "Supporting evidence files cannot be empty"
                        )
                    destination.flush()
                    if extension in SPREADSHEET_TYPES:
                        destination.seek(0)
                        validate_spreadsheet(destination, extension)
                    if extension in IMAGE_TYPES:
                        destination.seek(0)
                        validate_image(destination, extension)
                    if container is None:
                        os.fsync(destination.fileno())
                    else:
                        destination.seek(0)
                        # Track attempted uploads too: a lost response may follow a successful write.
                        name = settings.prefix + key
                        uploaded.append(name)
                        try:
                            container.upload_blob(
                                name,
                                destination,
                                length=size,
                                overwrite=False,
                                content_settings=ContentSettings(
                                    content_type=MEDIA_TYPES[extension]
                                ),
                                timeout=30,
                            )
                        except ResourceExistsError:
                            # A collision is not our upload and must never be deleted as compensation.
                            uploaded.pop()
                            raise
                attachments.append(
                    Attachment(key, filename, MEDIA_TYPES[extension], size)
                )
            yield attachments
        except Exception:
            for path in created:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    logger.exception(
                        "Could not remove uncommitted Data Issue evidence %s", path.name
                    )
            if container is not None:
                for name in uploaded:
                    try:
                        container.delete_blob(name, timeout=30)
                    except ResourceNotFoundError:
                        pass
                    except AzureError:
                        logger.exception(
                            "Could not remove uncommitted Data Issue Azure evidence %s",
                            name,
                        )
            raise

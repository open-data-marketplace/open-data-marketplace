"""Verify private Data Issue evidence without contacting Azure or a database."""

import asyncio
import logging
import struct
import zlib
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock
from zipfile import ZipFile

import pytest
from azure.core.exceptions import AzureError, ResourceExistsError, ResourceNotFoundError
from azure.storage.blob import ContainerClient
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.testclient import TestClient
from openpyxl import Workbook
from PIL import Image
from sqlalchemy.orm import Session

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_issues import attachments, evidence_storage, router
from app.data_issues.evidence_storage import evidence_storage_settings
from app.data_issues.model import DataIssueEvidence
from app.users.model import User

KEY = "a" * 32
# Build exactly 10 MiB of ordinary CSV rows instead of one unbounded field.
MAX_CSV = (b"x" * 1023 + b"\n") * (attachments.MAX_FILE_BYTES // 1024)


def workbook_bytes(kind: str = "values") -> bytes:
    # Construct workbook fixtures with ordinary Excel tooling and synthetic values.
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["Metric", "Value"])
    sheet.append(["count", "=1+1" if kind == "formula" else -2])
    if kind == "hyperlink":
        sheet["A2"].hyperlink = "https://example.test/"
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    if kind == "embedded":
        with ZipFile(output, "a") as archive:
            archive.writestr("xl/embeddings/object.bin", b"fixture")
    return output.getvalue()


@pytest.fixture(autouse=True)
def local_storage(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # A developer's deployment settings must not redirect regression evidence to live storage.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", "local")
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_DIRECTORY", str(tmp_path))


@pytest.fixture
def azure(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    # Exercise SDK calls and resource lifetimes without requiring credentials or network access.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", "azure")
    monkeypatch.setenv(
        "DATA_ISSUE_EVIDENCE_AZURE_ACCOUNT_URL",
        "https://evidence.blob.core.windows.net",
    )
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_AZURE_CONTAINER", "marketplace-evidence")
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_AZURE_PREFIX", "data-issues/")
    monkeypatch.delenv("DATA_ISSUE_EVIDENCE_AZURE_CLIENT_ID", raising=False)
    container = MagicMock(spec=ContainerClient)
    service = MagicMock()
    service.return_value.__enter__.return_value.get_container_client.return_value = (
        container
    )
    monkeypatch.setattr(evidence_storage, "BlobServiceClient", service)
    monkeypatch.setattr(evidence_storage, "DefaultAzureCredential", MagicMock())
    monkeypatch.setattr(evidence_storage, "outbound_tls_verification", lambda: True)
    container.download_blob.return_value.chunks.return_value = [b"a,b\n1,2"]
    return container


def upload(content: bytes = b"a,b\n1,2", filename: str = "review.csv") -> UploadFile:
    # Supporting evidence retains its original display name but never uses it as a storage key.
    return UploadFile(filename=filename, file=BytesIO(content))


def test_local_storage_remains_default(monkeypatch: pytest.MonkeyPatch) -> None:
    # Missing and blank optional values preserve existing development behavior.
    for value in (None, "", "   "):
        if value is None:
            monkeypatch.delenv("DATA_ISSUE_EVIDENCE_STORAGE", raising=False)
        else:
            monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", value)
        assert evidence_storage_settings().backend == "local"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DATA_ISSUE_EVIDENCE_STORAGE", "azuer"),
        ("DATA_ISSUE_EVIDENCE_AZURE_ACCOUNT_URL", ""),
        ("DATA_ISSUE_EVIDENCE_AZURE_ACCOUNT_URL", "http://example.test"),
        ("DATA_ISSUE_EVIDENCE_AZURE_ACCOUNT_URL", "https://user:secret@example.test"),
        ("DATA_ISSUE_EVIDENCE_AZURE_ACCOUNT_URL", "https://example.test/?sig=secret"),
        ("DATA_ISSUE_EVIDENCE_AZURE_ACCOUNT_URL", "https://example.test/container"),
        ("DATA_ISSUE_EVIDENCE_AZURE_ACCOUNT_URL", "https://example.test:invalid"),
        ("DATA_ISSUE_EVIDENCE_AZURE_CONTAINER", ""),
        ("DATA_ISSUE_EVIDENCE_AZURE_CONTAINER", "Invalid"),
        ("DATA_ISSUE_EVIDENCE_AZURE_CONTAINER", "a--b"),
        ("DATA_ISSUE_EVIDENCE_AZURE_PREFIX", "../evidence"),
        ("DATA_ISSUE_EVIDENCE_AZURE_PREFIX", "evidence//files"),
    ],
)
def test_invalid_configuration_fails_explicitly(
    azure: MagicMock, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    # Invalid Azure settings cannot silently send evidence to the filesystem or expose secrets.
    monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError, match=name) as error:
        evidence_storage_settings()
    assert "secret" not in str(error.value)
    azure.upload_blob.assert_not_called()


def test_local_files_are_private_and_rolled_back(tmp_path: Path) -> None:
    # Local evidence keeps its current opaque keys, permissions and transaction compensation.
    with attachments.store_files([upload()]) as saved:
        path = attachments.attachment_path(saved[0].key)
        assert path.read_bytes() == b"a,b\n1,2"
        assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError, match="transaction failed"):
        with attachments.store_files([upload()]):
            raise ValueError("transaction failed")
    assert list(tmp_path.iterdir()) == [path]


def test_azure_upload_retains_metadata_without_local_files(
    azure: MagicMock, tmp_path: Path
) -> None:
    # Only the validated bytes reach the private container, under an opaque prefixed key.
    captured: list[bytes] = []

    def retain(_name: str, source: BytesIO, **_kwargs: object) -> None:
        captured.append(source.read())

    azure.upload_blob.side_effect = retain
    with attachments.store_files([upload()]) as saved:
        assert len(saved) == 1
        assert saved[0].filename == "review.csv"
        assert saved[0].media_type == "text/csv"
        assert saved[0].size_bytes == 7
        assert len(saved[0].key) == 32
    call = azure.upload_blob.call_args
    assert call.args[0] == "data-issues/" + saved[0].key
    assert call.kwargs["overwrite"] is False
    assert call.kwargs["length"] == 7
    assert call.kwargs["content_settings"].content_type == "text/csv"
    assert captured == [b"a,b\n1,2"]
    assert list(tmp_path.iterdir()) == []
    azure.delete_blob.assert_not_called()


@pytest.mark.parametrize("failure", ["upload", "transaction", "second-file"])
def test_azure_failure_cleans_up_attempted_uploads(
    azure: MagicMock, failure: str
) -> None:
    # Lost upload responses and failed revisions must not leave new committed-looking evidence.
    files = [upload()]
    if failure == "upload":
        azure.upload_blob.side_effect = AzureError("unavailable")
    if failure == "second-file":
        files.append(upload(filename="unsafe.exe"))
    expected = (
        OSError
        if failure == "upload"
        else (HTTPException if failure == "second-file" else ValueError)
    )
    with pytest.raises(expected):
        with attachments.store_files(files):
            raise ValueError("transaction failed")
    assert azure.delete_blob.call_args.args[0] == azure.upload_blob.call_args.args[0]


@pytest.mark.parametrize("missing", [False, True])
def test_cleanup_failure_does_not_hide_original_error(
    azure: MagicMock, caplog: pytest.LogCaptureFixture, missing: bool
) -> None:
    # Missing blobs need no cleanup; genuine cleanup failures are logged for reconciliation.
    azure.delete_blob.side_effect = (
        ResourceNotFoundError("missing") if missing else AzureError("unavailable")
    )
    with caplog.at_level(logging.ERROR), pytest.raises(ValueError, match="original"):
        with attachments.store_files([upload()]):
            raise ValueError("original")
    assert ("Could not remove uncommitted" in caplog.text) is not missing


def test_azure_collision_does_not_delete_existing_evidence(azure: MagicMock) -> None:
    # Even an opaque-key collision must leave somebody else's previously retained evidence intact.
    azure.upload_blob.side_effect = ResourceExistsError("Already retained")
    with pytest.raises(OSError):
        with attachments.store_files([upload()]):
            pytest.fail("A colliding key was accepted")
    azure.delete_blob.assert_not_called()


@pytest.mark.parametrize("backend", ["local", "azure"])
def test_exact_limits_are_accepted(
    azure: MagicMock, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    # Evidence at the published limits is valid, not just evidence comfortably below them.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", backend)
    with attachments.store_files([upload(MAX_CSV) for _ in range(2)]) as saved:
        assert sum(row.size_bytes for row in saved) == attachments.MAX_TOTAL_BYTES
    with attachments.store_files([upload() for _ in range(5)]) as saved:
        assert len(saved) == attachments.MAX_FILES


@pytest.mark.parametrize("backend", ["local", "azure"])
@pytest.mark.parametrize(
    ("filename", "content", "status"),
    [
        ("../escape.csv", b"x", 422),
        ("unsafe.exe", b"x", 422),
        ("empty.csv", b"", 422),
        ("large.csv", b"x" * (attachments.MAX_FILE_BYTES + 1), 413),
    ],
)
def test_upload_validation_applies_to_both_backends(
    azure: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    backend: str,
    filename: str,
    content: bytes,
    status: int,
) -> None:
    # Reject unsafe evidence before it reaches Azure and remove partial local writes.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", backend)
    with pytest.raises(HTTPException) as error:
        with attachments.store_files([upload(content, filename)]):
            pytest.fail("Invalid evidence was accepted")
    assert error.value.status_code == status
    assert list(tmp_path.iterdir()) == []
    azure.upload_blob.assert_not_called()


@pytest.mark.parametrize("backend", ["local", "azure"])
def test_file_count_and_total_limits(
    azure: MagicMock, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, backend: str
) -> None:
    # Both storage choices retain the existing five-file and twenty-megabyte request limits.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", backend)
    with pytest.raises(HTTPException) as error:
        with attachments.store_files([upload() for _ in range(6)]):
            pytest.fail("Too many evidence files were accepted")
    assert error.value.status_code == 422
    files = [
        upload(MAX_CSV),
        upload(MAX_CSV),
        upload(b"x"),
    ]
    with pytest.raises(HTTPException) as error:
        with attachments.store_files(files):
            pytest.fail("Excessive total evidence was accepted")
    assert error.value.status_code == 413
    assert list(tmp_path.iterdir()) == []
    if backend == "azure":
        assert azure.delete_blob.call_count == 2


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    # Exercise the actual download route and dependency boundary without database operations.
    db = MagicMock(spec=Session)
    db.get.return_value = DataIssueEvidence(
        issue_id=1,
        attachment_ref=KEY,
        attachment_filename="review.csv",
        attachment_media_type="text/csv",
    )
    monkeypatch.setattr(router.service, "checked_issue", MagicMock())
    app = FastAPI()
    app.include_router(router.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: User(id=1)
    with TestClient(app) as browser:
        yield browser


@pytest.mark.parametrize("backend", ["local", "azure"])
def test_authorized_download_preserves_bytes_and_headers(
    azure: MagicMock,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
) -> None:
    # Switching storage must not change the authorized browser download contract.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", backend)
    attachments.attachment_path(KEY).write_bytes(b"a,b\n1,2")
    response = client.get("/data-issues/1/evidence/1/file")
    assert response.status_code == 200
    assert response.content == b"a,b\n1,2"
    assert response.headers["content-length"] == "7"
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "attachment" in response.headers["content-disposition"]
    assert "review.csv" in response.headers["content-disposition"]
    if backend == "azure":
        azure.download_blob.assert_called_once_with("data-issues/" + KEY, timeout=30)


@pytest.mark.parametrize("backend", ["local", "azure"])
def test_visibility_checked_before_storage(
    azure: MagicMock, client: TestClient, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    # Knowing an attachment identifier never bypasses the owning issue's visibility.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", backend)
    monkeypatch.setattr(
        router.service,
        "checked_issue",
        MagicMock(side_effect=HTTPException(404, "Not found")),
    )
    assert client.get("/data-issues/1/evidence/1/file").status_code == 404
    azure.download_blob.assert_not_called()


@pytest.mark.parametrize(
    ("failure", "status"),
    [
        ("missing", 404),
        ("unavailable", 503),
        ("during-download", 503),
        ("oversized", 503),
    ],
)
def test_azure_download_errors_are_deliberate(
    azure: MagicMock, client: TestClient, failure: str, status: int
) -> None:
    # Remote failures occur before response headers and never disclose Azure exception details.
    if failure == "missing":
        azure.download_blob.side_effect = ResourceNotFoundError("private details")
    elif failure == "unavailable":
        azure.download_blob.side_effect = AzureError("private details")
    elif failure == "during-download":
        azure.download_blob.return_value.chunks.side_effect = AzureError(
            "private details"
        )
    else:
        azure.download_blob.return_value.chunks.return_value = [
            b"x" * (attachments.MAX_FILE_BYTES + 1)
        ]
    response = client.get("/data-issues/1/evidence/1/file")
    assert response.status_code == status
    assert "private details" not in response.text


def test_custom_prefix_identity_and_client_lifetimes(
    azure: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A user-assigned runtime identity is independent from GitHub's deployment identity.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_AZURE_PREFIX", "team/evidence/")
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_AZURE_CLIENT_ID", "runtime-identity")
    with attachments.store_files([upload()]) as saved:
        assert azure.upload_blob.call_args.args[0] == "team/evidence/" + saved[0].key
    credential = evidence_storage.DefaultAzureCredential
    assert isinstance(credential, MagicMock)
    assert (
        credential.call_args.kwargs["managed_identity_client_id"] == "runtime-identity"
    )
    credential.return_value.__exit__.assert_called_once()
    service = evidence_storage.BlobServiceClient
    assert isinstance(service, MagicMock)
    service.return_value.__exit__.assert_called_once()


@pytest.mark.parametrize("key", ["../secret", "a" * 31, "A" * 32, "x" * 32])
def test_invalid_keys_never_access_storage(azure: MagicMock, key: str) -> None:
    # Persisted references are constrained to the same opaque identifiers as local storage.
    with pytest.raises(HTTPException) as error:
        attachments.download_file(key, "review.csv", "text/csv")
    assert error.value.status_code == 404
    azure.download_blob.assert_not_called()


def test_legacy_evidence_without_filename_downloads_as_attachment(
    azure: MagicMock,
) -> None:
    # Older metadata may lack a filename, but the browser must still treat it as a download.
    azure.download_blob.return_value.chunks.return_value = [b"fixture"]
    response = attachments.download_file("a" * 32, None, "text/plain")
    assert response.headers["content-disposition"].startswith("attachment;")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.background is not None
    asyncio.run(response.background())


@pytest.mark.parametrize("backend", ["local", "azure"])
@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("formula.csv", b'name,value\namount,"=1+1"'),
        ("locale.csv", "name;value\namount;\u200b＝1+1".encode()),
        ("separator.csv", b"sep=;\nvalue"),
        ("markup.csv", b"<html><body>Fixture</body></html>"),
        ("binary.csv", b"a,b\n\x00\xff"),
        ("invalid.xlsx", b"name,value\namount,2"),
        ("formula.xlsx", workbook_bytes("formula")),
        ("hyperlink.xlsx", workbook_bytes("hyperlink")),
        ("embedded.xlsx", workbook_bytes("embedded")),
        ("legacy.xls", b"legacy fixture"),
    ],
)
def test_upload_rejects_active_or_mislabelled_spreadsheets(
    azure: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    backend: str,
    name: str,
    content: bytes,
) -> None:
    # No rejected payload survives local writes or enters the private Blob container.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", backend)
    with pytest.raises(HTTPException, match="422"):
        with attachments.store_files([upload(content, name)]):
            pytest.fail("Unsafe evidence was retained")
    assert list(tmp_path.iterdir()) == []
    azure.upload_blob.assert_not_called()


@pytest.mark.parametrize("backend", ["local", "azure"])
@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("values.csv", b"\xef\xbb\xbfid,value\n1,-12.5\n2,+3"),
        ("values.xlsx", workbook_bytes()),
    ],
)
def test_passive_spreadsheets_keep_original_evidence(
    azure: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
    name: str,
    content: bytes,
) -> None:
    # Validation does not modify signed-off evidence, regardless of the storage backend.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", backend)
    if backend == "azure":
        azure.upload_blob.side_effect = lambda _key, source, **_kw: setattr(
            azure, "fixture_bytes", source.read()
        )
    with attachments.store_files([upload(content, name)]) as saved:
        record = saved[0]
    assert record.filename == name and record.size_bytes == len(content)
    retained = (
        azure.fixture_bytes
        if backend == "azure"
        else attachments.attachment_path(record.key).read_bytes()
    )
    assert retained == content


@pytest.mark.parametrize("backend", ["local", "azure"])
def test_authorized_route_blocks_unsafe_historical_evidence(
    azure: MagicMock,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
) -> None:
    # Old uploads are checked before either backend returns file bytes or attachment headers.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", backend)
    content = b"metric,value\ncount,=1+1"
    path = attachments.attachment_path(KEY)
    path.write_bytes(content)
    azure.download_blob.return_value.chunks.return_value = [content]
    response = client.get("/data-issues/1/evidence/1/file")
    assert response.status_code == 422
    assert "content-disposition" not in response.headers
    assert "formula-free" in response.json()["detail"]
    assert path.read_bytes() == content


@pytest.mark.parametrize("backend", ["local", "azure"])
@pytest.mark.parametrize(
    ("name", "media", "content"),
    [
        ("legacy.xls", "application/octet-stream", b"legacy fixture"),
        ("evidence", attachments.SPREADSHEET_TYPES[".xlsx"], workbook_bytes("formula")),
    ],
)
def test_existing_workbooks_are_checked_by_filename_or_media_type(
    azure: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
    name: str,
    media: str,
    content: bytes,
) -> None:
    # A missing type or extension on the old record cannot bypass validation.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", backend)
    attachments.attachment_path(KEY).write_bytes(content)
    azure.download_blob.return_value.chunks.return_value = [content]
    with pytest.raises(HTTPException, match="422"):
        attachments.download_file(KEY, name, media)


@pytest.mark.parametrize(
    "limit,budget,worksheet",
    [
        ("MAX_XML_DEPTH", 32, "<a>" * 80 + "</a>" * 80),
        ("MAX_XML_ELEMENTS", 2048, "<a/>" * 2100),
    ],
)
def test_passive_workbook_evidence_bounds_xml_structure(
    monkeypatch, limit, budget, worksheet
):
    # Even inert worksheet content must fit the shared workbook XML budget.
    from io import BytesIO
    from zipfile import ZipFile

    from openpyxl import Workbook

    from app.core import workbook_xml

    original = BytesIO()
    Workbook().save(original)
    monkeypatch.setattr(workbook_xml, limit, budget)
    original.seek(0)
    attachments.validate_spreadsheet(original, ".xlsx")
    rewritten = BytesIO()
    with ZipFile(original) as source, ZipFile(rewritten, "w") as target:
        for name in source.namelist():
            content = source.read(name)
            if name == "xl/worksheets/sheet1.xml":
                content = content.replace(
                    b"</worksheet>", worksheet.encode() + b"</worksheet>"
                )
            target.writestr(name, content)
    rewritten.seek(0)
    with pytest.raises(HTTPException) as error:
        attachments.validate_spreadsheet(rewritten, ".xlsx")
    assert error.value.status_code == 422


def image_bytes(kind: str = "PNG", *, animated: bool = False) -> bytes:
    # Real encoders produce small representative evidence fixtures without external files.
    output = BytesIO()
    with Image.new("RGB", (16, 16), "white") as image:
        if animated:
            with Image.new("RGB", (16, 16), "black") as other:
                image.save(output, format=kind, save_all=True, append_images=[other])
        else:
            image.save(output, format=kind)
    return output.getvalue()


def oversized_png(width: int, height: int) -> bytes:
    # A tiny compressed file can advertise enormous decoded dimensions in its header.
    content = image_bytes()
    header = struct.pack(">II", width, height) + content[24:29]
    return (
        content[:16]
        + header
        + struct.pack(">I", zlib.crc32(b"IHDR" + header))
        + content[33:]
    )


@pytest.mark.parametrize("backend", ["local", "azure"])
@pytest.mark.parametrize(
    "name,content",
    [
        ("fake.png", b"<html>not an image</html>"),
        ("wrong.png", image_bytes("JPEG")),
        ("wrong.jpg", image_bytes()),
        ("truncated.jpg", image_bytes("JPEG")[:-12]),
        ("truncated.png", image_bytes()[:-15]),
        ("animated.png", image_bytes(animated=True)),
        ("wide.png", oversized_png(8193, 1)),
        ("pixels.png", oversized_png(5000, 5000)),
        ("bomb.png", oversized_png(100_000, 100_000)),
    ],
)
def test_unsafe_images_never_reach_evidence_storage(
    azure, monkeypatch, tmp_path, backend, name, content
):
    # Invalid or unbounded images cannot remain as local files or reach the Blob container.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", backend)
    with pytest.raises(HTTPException) as error:
        with attachments.store_files([upload(content, name)]):
            pytest.fail("Unsafe image was retained")
    assert error.value.status_code == 422
    assert list(tmp_path.iterdir()) == []
    azure.upload_blob.assert_not_called()


@pytest.mark.parametrize("backend", ["local", "azure"])
@pytest.mark.parametrize(
    "kind,suffix", [("PNG", ".png"), ("JPEG", ".jpg"), ("JPEG", ".jpeg")]
)
def test_valid_image_evidence_preserves_original_bytes(
    azure, monkeypatch, backend, kind, suffix
):
    # Safe images retain their original evidence and continue downloading from either backend.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", backend)
    content = image_bytes(kind)
    if backend == "azure":
        azure.upload_blob.side_effect = lambda _key, source, **_kw: setattr(
            azure, "fixture_bytes", source.read()
        )
    with attachments.store_files([upload(content, "proof" + suffix)]) as saved:
        evidence = saved[0]
    retained = (
        azure.fixture_bytes
        if backend == "azure"
        else attachments.attachment_path(evidence.key).read_bytes()
    )
    assert retained == content
    azure.download_blob.return_value.chunks.return_value = [content]
    app = FastAPI()
    app.get("/file")(
        lambda: attachments.download_file(
            evidence.key, evidence.filename, evidence.media_type
        )
    )
    response = TestClient(app).get("/file")
    assert response.status_code == 200 and response.content == content
    assert response.headers["content-type"] == attachments.MEDIA_TYPES[suffix]
    assert int(response.headers["content-length"]) == len(content)
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("backend", ["local", "azure"])
@pytest.mark.parametrize(
    "name,media",
    [("proof.png", "image/png"), ("evidence", "image/png"), ("proof.png", None)],
)
def test_download_blocks_historical_image_bombs(
    azure, monkeypatch, client, backend, name, media
):
    # Old evidence must pass the same budget before any image bytes are delivered to a viewer.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", backend)
    content = oversized_png(5000, 5000)
    attachments.attachment_path(KEY).write_bytes(content)
    azure.download_blob.return_value.chunks.return_value = [content]
    db = client.app.dependency_overrides[get_db]()
    db.get.return_value.attachment_filename = name
    db.get.return_value.attachment_media_type = media
    response = client.get("/data-issues/1/evidence/1/file")
    assert response.status_code == 422
    assert "content-disposition" not in response.headers
    assert "20 million pixels" in response.json()["detail"]
    assert attachments.attachment_path(KEY).read_bytes() == content

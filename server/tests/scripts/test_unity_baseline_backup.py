"""Backup capacity and credential boundaries are independent of scan validity."""

from types import SimpleNamespace

import pytest
from sqlalchemy.engine import URL

from scripts import unity_baseline_backup as backup


def test_local_identity_and_capacity_fail_before_launch(tmp_path, monkeypatch):
    # A backup must never target an arbitrary server or consume protected staging headroom.
    monkeypatch.setattr(
        backup.subprocess,
        "Popen",
        lambda *_args, **_kwargs: pytest.fail("No process allowed"),
    )
    with pytest.raises(ValueError, match="local"):
        backup.archive(
            URL.create("postgresql", host="remote", database="db"),
            tmp_path / "remote",
            "snapshot",
        )
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda _: SimpleNamespace(free=10))
    with pytest.raises(ValueError, match="capacity"):
        backup.archive(
            URL.create("postgresql", host="127.0.0.1", database="db"),
            tmp_path / "local",
            "snapshot",
            maximum_bytes=8,
            reserve_bytes=8,
        )
    assert not (tmp_path / "local").exists()


def test_password_escaping_and_streamed_checksum(tmp_path):
    # libpq separators are escaped without placing the original credential into any command.
    assert backup.escape_password("a:b\\c") == "a\\:b\\\\c"
    path = tmp_path / "archive"
    path.write_bytes(b"abc")
    assert (
        backup.checksum(path)
        == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )

"""Launcher retries cannot alter earlier outcomes or mislabel broken browser evidence."""

import json
import multiprocessing
import os
import sys
import zipfile
from pathlib import Path

import pytest

from scripts.scan_harness import (
    begin_attempt,
    finish_attempt,
    supervise,
    validate_trace,
)


def late_exit(root: str, connection) -> None:
    # The old launcher remains alive while a newer controller attempt finishes.
    folder = Path(root)
    identifier = begin_attempt(folder, "old process")
    connection.send(identifier)
    connection.recv()
    finish_attempt(folder, identifier, 1)
    connection.close()


def test_stale_process_never_rewrites_new_attempt(tmp_path):
    # Reproduce the actual late-launcher ordering across independent OS processes.
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe()
    process = context.Process(target=late_exit, args=(str(tmp_path), child))
    process.start()
    assert parent.poll(10)
    old = parent.recv()
    new = begin_attempt(tmp_path, "retry")
    finish_attempt(tmp_path, new, 0)
    parent.send("finish")
    process.join(10)
    assert process.exitcode == 0
    assert json.loads((tmp_path / "current.json").read_text()) == {"attempt": new}
    assert json.loads((tmp_path / old / "outcome.json").read_text())["exit_code"] == 1
    assert json.loads((tmp_path / new / "outcome.json").read_text())["exit_code"] == 0
    with pytest.raises(FileExistsError):
        finish_attempt(tmp_path, old, 0)
    parent.close()


@pytest.mark.parametrize("exit_code", [0, 7])
def test_supervision_records_actual_exit(tmp_path, exit_code):
    # Failed commands remain failed; a later retry never converts the original process result.
    assert (
        supervise(
            tmp_path,
            [sys.executable, "-c", f"raise SystemExit({exit_code})"],
            tmp_path,
            dict(os.environ),
        )
        == exit_code
    )
    identifier = json.loads((tmp_path / "current.json").read_text())["attempt"]
    assert (
        json.loads((tmp_path / identifier / "outcome.json").read_text())["exit_code"]
        == exit_code
    )


def test_spawn_failure_is_an_immutable_outcome(tmp_path):
    # Even a controller that never starts receives a distinct failed receipt.
    assert (
        supervise(tmp_path, [str(tmp_path / "absent")], tmp_path, dict(os.environ))
        == 125
    )


def test_trace_failure_is_not_scan_validity(tmp_path):
    # Exact validity survives missing/broken optional trace evidence, without claiming that trace is usable.
    path = tmp_path / "trace.zip"
    path.write_bytes(b"interrupted")
    assert validate_trace(path)["usable"] is False
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("0.trace", '{"type":"context-options"}\n')
    assert validate_trace(path)["usable"] is True
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("../0.trace", "unsafe")
    assert validate_trace(path)["usable"] is False


def test_valid_zip_with_invalid_events_is_unusable(tmp_path):
    # A successful archive checksum cannot hide a truncated JSON trace stream.
    path = tmp_path / "events.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("0.trace", '{"type":')
    assert validate_trace(path)["usable"] is False

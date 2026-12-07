"""Attempt-qualified local scan supervision and independent browser-evidence checks."""

import fcntl
import json
import os
import subprocess
import time
import uuid
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def write_once(path: Path, value: object) -> None:
    # A completed attempt is evidence: neither a stale owner nor a retry may replace it.
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        path.chmod(0o600)
        json.dump(value, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())


@contextmanager
def ledger_lock(root: Path) -> Iterator[None]:
    # Serialize only short filesystem bookkeeping, never controller execution or remote work.
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def begin_attempt(root: Path, purpose: str) -> str:
    # Each launcher receives a distinct immutable identity, including failed and resumed controllers.
    identifier = uuid.uuid4().hex
    with ledger_lock(root):
        write_once(
            root / identifier / "start.json",
            {
                "attempt": identifier,
                "purpose": purpose,
                "launcher_pid": os.getpid(),
                "started_at_epoch": time.time(),
            },
        )
        temporary = root / "current.tmp"
        temporary.write_text(json.dumps({"attempt": identifier}))
        temporary.replace(root / "current.json")
    return identifier


def finish_attempt(root: Path, identifier: str, exit_code: int) -> None:
    # Outcomes belong to their own attempt; the current pointer is never rewritten on exit.
    with ledger_lock(root):
        if not (root / identifier / "start.json").is_file():
            raise ValueError("Unknown controller attempt")
        write_once(
            root / identifier / "outcome.json",
            {
                "attempt": identifier,
                "exit_code": exit_code,
                "completed_at_epoch": time.time(),
            },
        )


def supervise(root: Path, command: list[str], cwd: Path, env: dict[str, str]) -> int:
    # Only the requested controller runs; saved scan receipts remain responsible for replay decisions.
    identifier = begin_attempt(root, "focused unchanged scan")
    with (root / identifier / "controller.log").open("x") as output:
        try:
            process = subprocess.Popen(
                command, cwd=cwd, env=env, stdout=output, stderr=output
            )
        except OSError:
            finish_attempt(root, identifier, 125)
            return 125
        write_once(root / identifier / "process.json", {"pid": process.pid})
        code = process.wait()
    finish_attempt(root, identifier, code)
    return code


def validate_trace(path: Path) -> dict[str, object]:
    # Trace availability is separate from exact scan validity; never delete an invalid archive.
    result: dict[str, object] = {"path": str(path), "usable": False}
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if (
                len(entries) > 100_000
                or sum(item.file_size for item in entries) > 64 * 1024**3
            ):
                raise ValueError("Trace exceeds validation budget")
            if any(
                Path(item.filename).is_absolute() or ".." in Path(item.filename).parts
                for item in entries
            ):
                raise ValueError("Unsafe archive member")
            if not any(item.filename.endswith(".trace") for item in entries):
                raise ValueError("No Playwright trace events")
            # Valid ZIP bytes alone do not prove Playwright can read its event stream.
            event_count = 0
            for item in entries:
                if not item.filename.endswith(".trace"):
                    continue
                with archive.open(item) as stream:
                    while line := stream.readline(8 * 1024**2 + 1):
                        if len(line) > 8 * 1024**2:
                            raise ValueError("Trace event exceeds validation budget")
                        event = json.loads(line)
                        if not isinstance(event, dict) or not isinstance(
                            event.get("type"), str
                        ):
                            raise ValueError("Invalid trace event")
                        event_count += 1
            if not event_count:
                raise ValueError("Empty trace event stream")
            failed = archive.testzip()
            if failed is not None:
                raise ValueError("Trace member checksum failed")
            result.update(
                usable=True,
                events=event_count,
                members=len(entries),
                uncompressed_bytes=sum(item.file_size for item in entries),
            )
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile):
        # Provider data, archive contents and authentication material never enter diagnostic messages.
        result["reason"] = "missing_invalid_or_over_budget_archive"
    return result

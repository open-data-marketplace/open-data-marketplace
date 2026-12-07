"""Capacity-fenced PostgreSQL archive creation; restore proof is reported separately."""

import hashlib
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from sqlalchemy.engine import URL

from scripts.scan_harness import write_once


def checksum(path: Path) -> str:
    # Stream large archives without loading database contents or secrets into reports.
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def escape_password(value: str) -> str:
    # libpq credentials stay in a temporary private file, never command arguments or evidence output.
    return value.replace("\\", "\\\\").replace(":", "\\:")


def archive(
    url: URL,
    output: Path,
    snapshot: str,
    *,
    maximum_bytes: int = 24 * 1024**3,
    reserve_bytes: int = 50 * 1024**3,
) -> dict:
    # A hard output cap protects retained staging/evidence when another restore volume is unavailable.
    if url.host not in {"127.0.0.1", "localhost", "::1"} or not url.database:
        raise ValueError("Backup requires a verified local database")
    if shutil.disk_usage(output.parent).free < maximum_bytes + reserve_bytes:
        raise ValueError(
            "Insufficient capacity for bounded backup and protected reserve"
        )
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    path = output / "database.partial.dump"
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="credentials-", dir=output) as secret:
        passfile = Path(secret) / "pgpass"
        passfile.write_text(
            ":".join(
                escape_password(str(value or ""))
                for value in (
                    url.host,
                    url.port or 5432,
                    url.database,
                    url.username,
                    url.password,
                )
            )
            + "\n"
        )
        passfile.chmod(0o600)
        env = {
            **os.environ,
            "PGPASSFILE": str(passfile),
            "PGAPPNAME": "unity_acceptance_backup",
        }
        env.pop("PGPASSWORD", None)
        env.pop("PGOPTIONS", None)
        command = [
            "pg_dump",
            "--no-password",
            "--format=custom",
            "--compress=zstd:3",
            "--lock-wait-timeout=5s",
            "--snapshot=" + snapshot,
            "--host=" + url.host,
            "--port=" + str(url.port or 5432),
            "--username=" + str(url.username),
            "--dbname=" + url.database,
            "--file=" + str(path),
        ]
        with (output / "dump.log").open("x") as log:
            process = subprocess.Popen(command, env=env, stdout=log, stderr=log)
            while process.poll() is None:
                if (
                    path.exists() and path.stat().st_size > maximum_bytes
                ) or shutil.disk_usage(output).free < reserve_bytes:
                    process.terminate()
                    process.wait(timeout=30)
                    write_once(
                        output / "failure.json",
                        {"reason": "capacity_fence", "partial_retained": str(path)},
                    )
                    raise RuntimeError(
                        "Backup exceeded its capacity fence; partial evidence retained"
                    )
                time.sleep(1)
        if process.returncode != 0:
            write_once(
                output / "failure.json",
                {"reason": "pg_dump_failed", "exit_code": process.returncode},
            )
            raise RuntimeError(
                "Backup failed; sanitized status and private log retained"
            )
    completed = output / "database.dump"
    path.rename(completed)
    completed.chmod(0o600)
    with (output / "toc.txt").open("x") as toc:
        subprocess.run(["pg_restore", "--list", str(completed)], stdout=toc, check=True)
    # Decode the whole archive, not merely its header/TOC; this is still not a full database restore.
    with (output / "decode.log").open("x") as log:
        subprocess.run(
            ["pg_restore", "--file=/dev/null", str(completed)],
            stdout=log,
            stderr=log,
            check=True,
        )
    result = {
        "archive": str(completed),
        "bytes": completed.stat().st_size,
        "sha256": checksum(completed),
        "format": "PostgreSQL custom/zstd3",
        "exported_snapshot": snapshot,
        "archive_decode_verified": True,
        "full_restore_verified": False,
        "seconds": time.monotonic() - started,
        "capacity_cap_bytes": maximum_bytes,
        "reserve_bytes": reserve_bytes,
        "restore_requirement": "Restore into an isolated PostgreSQL17 instance; reconcile exact manifests before replacement of any live database",
    }
    write_once(output / "manifest.json", result)
    return result

"""Local test-only crash injection at a committed catalog lease; never repair queue state."""

import json
import os
import signal
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy import Engine, text


def crash_owned_workers(
    engine: Engine,
    run_id: int,
    epoch: int,
    worker_pids: Sequence[int],
    evidence: Path,
) -> dict[str, object] | None:
    # The caller verifies its exclusive local worker roster; never signal the observer or an ambiguous pool.
    if (
        len(worker_pids) != 3
        or len(set(worker_pids)) != 3
        or any(pid <= 1 or pid == os.getpid() for pid in worker_pids)
    ):
        raise ValueError("Crash control requires exactly three owned worker processes.")
    # Check the shared queue before even a brief pause; recheck again inside capture for concurrent admission.
    with engine.connect() as db:
        active_runs = set(
            db.scalars(
                text(
                    "SELECT id FROM source_system_sync_run WHERE status IN ('queued','running')"
                )
            )
        )
        if active_runs != {run_id}:
            raise RuntimeError("Another source scan conflicts with the crash control.")
    stopped: list[int] = []
    killed: list[int] = []
    began = time.monotonic()
    try:
        # Pause outside a database transaction so a normal quantum cannot release its lease between capture and death.
        for pid in worker_pids:
            os.kill(pid, signal.SIGSTOP)
            stopped.append(pid)
        deadline = time.monotonic() + 2
        while True:
            states = subprocess.check_output(
                ["ps", "-o", "stat=", "-p", ",".join(map(str, stopped))], text=True
            ).split()
            if len(states) == 3 and all(state.startswith("T") for state in states):
                break
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    "Owned workers did not pause within the control budget."
                )
            time.sleep(0.02)
        with engine.begin() as db:
            # Preserve another source scan instead of interrupting workers that might now serve it.
            active_runs = set(
                db.scalars(
                    text(
                        "SELECT id FROM source_system_sync_run WHERE status IN ('queued','running')"
                    )
                )
            )
            if active_runs != {run_id}:
                raise RuntimeError(
                    "Another source scan conflicts with the crash control."
                )
            # Skip in-flight transactions; lock only a committed live lease, without changing a field or holding remote I/O.
            active = [
                dict(row)
                for row in db.execute(
                    text("""SELECT id,attempt,md5(token) AS token_hash,lease_expires_at,heartbeat_at,clock_timestamp() AS captured_database_time
                FROM source_staged_catalog_work WHERE run_id=:run AND epoch=:epoch AND status='running'
                 AND token IS NOT NULL AND lease_expires_at>clock_timestamp()+interval '30 seconds'
                ORDER BY id FOR UPDATE SKIP LOCKED"""),
                    {"run": run_id, "epoch": epoch},
                ).mappings()
            ]
            if not active:
                return None
            proof: dict[str, object] = {
                "at": time.time(),
                "run_id": run_id,
                "active": active,
                "requested_pids": list(worker_pids),
                "signal": "SIGKILL",
                "preparation_signal": "SIGSTOP",
                "paused_seconds_before_kill": time.monotonic() - began,
                "lease_capture": "Committed live lease locked briefly across local kill signals; no status, attempt, checkpoint or lease fields changed.",
            }
            evidence.write_text(json.dumps(proof, default=str, indent=2))
            for pid in worker_pids:
                os.kill(pid, signal.SIGKILL)
                killed.append(pid)
        proof["killed_pids"] = killed
        proof["control_seconds"] = time.monotonic() - began
        evidence.write_text(json.dumps(proof, default=str, indent=2))
        return proof
    finally:
        # A busy quantum is resumed and retried, never left suspended or edited into an owned state.
        for pid in stopped:
            if pid not in killed:
                try:
                    os.kill(pid, signal.SIGCONT)
                except ProcessLookupError:
                    pass

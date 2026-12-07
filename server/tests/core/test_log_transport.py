"""Exercise bounded framing, process shutdown, and collector failure."""

import asyncio
import io
import json
import subprocess
import sys
from threading import Event
from time import monotonic

import pytest

from app.core import log_transport


def test_reader_preserves_fragmented_utf8_and_rejects_untrusted_stdout():
    # Partial UTF-8, deep records, corrupt lines and torn EOF share one independent child stream.
    async def scenario():
        output = io.StringIO()
        writer = log_transport.RecordWriter(output)
        tag = "frame"
        record = json.dumps(
            {
                "event": "test",
                "logger": "test",
                "level": "info",
                "timestamp": "test",
                "field": "é" * 16000,
            },
            ensure_ascii=False,
        ).encode()
        reader = asyncio.StreamReader(limit=log_transport.MAX_FRAME_BYTES)
        task = asyncio.create_task(
            log_transport.forward_worker_records(
                reader, writer, tag=tag, production=True, draining=lambda: False
            )
        )
        first = b"frame " + record + b"\n"
        split = first.index(b"\xc3") + 1
        reader.feed_data(first[:split])
        await asyncio.sleep(0)
        reader.feed_data(first[split:] + b"private-invalid-output\nframe {malformed}\n")
        reader.feed_data(b"x" * (log_transport.MAX_FRAME_BYTES + 1))
        await asyncio.sleep(0)
        reader.feed_data(b"\n" + first + b"frame private-partial")
        reader.feed_eof()
        assert await task == 4
        await asyncio.to_thread(writer.flush)
        assert output.getvalue() == (record.decode() + "\n") * 2

    asyncio.run(scenario())


def test_permanently_blocked_collector_has_one_bounded_worker_drain(monkeypatch):
    # A stopped producer with several buffered records shares a single deadline.
    release = Event()
    entered = Event()
    monkeypatch.setattr(log_transport, "DRAIN_SECONDS", 0.05)

    class Blocked(io.StringIO):
        def write(self, value):
            entered.set()
            release.wait(timeout=4)
            return super().write(value)

    async def scenario():
        writer = log_transport.RecordWriter(Blocked())
        writer.offer("blocked\n")
        assert entered.wait(timeout=1)
        for _ in range(log_transport.QUEUE_DEPTH):
            writer.offer("queued\n")
        reader = asyncio.StreamReader()
        reader.feed_data(b"frame buffered\n" * 30)
        reader.feed_eof()
        start = monotonic()
        try:
            await log_transport.forward_worker_records(
                reader, writer, tag="frame", production=False, draining=lambda: True
            )
            await asyncio.to_thread(writer.flush)
            assert monotonic() - start < 0.5
            assert writer.notice_sent.is_set()
        finally:
            release.set()

    asyncio.run(scenario())


def test_disconnected_collector_never_appends_after_failed_record():
    # A failed write may have sent a prefix. A second write would splice another record onto it.
    class Broken(io.StringIO):
        def write(self, value):
            super().write(value[:3])
            raise BrokenPipeError("private stream path")

    output = Broken()
    writer = log_transport.RecordWriter(output)
    writer.offer("first\n")
    writer.flush()
    writer.offer("later\n")
    writer.flush()
    assert output.getvalue() == "fir"
    assert writer.notice_sent.is_set()


@pytest.mark.parametrize("disconnect", [False, True])
def test_process_exit_is_bounded_with_unavailable_stdout(disconnect):
    # Exercise the real inherited pipe and interpreter shutdown with no collector reads.
    source = """
import sys
from app.core import log_transport
log_transport.DRAIN_SECONDS = 0.1
writer = log_transport.enable_writer(sys.__stdout__)
writer.offer("x" * 900000 + "\\n")
writer.flush()
"""
    with subprocess.Popen(
        [sys.executable, "-c", source],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as process:
        assert process.stdout is not None and process.stderr is not None
        if disconnect:
            process.stdout.close()
        try:
            assert process.wait(timeout=5) == 0
        except subprocess.TimeoutExpired:
            process.kill()
            raise
        assert b"Marketplace logging transport lost output" in process.stderr.read()


@pytest.mark.parametrize("sig", ["SIGTERM", "SIGKILL"])
def test_supervisor_preserves_complete_records_across_signal_and_restart(
    sig, monkeypatch, tmp_path
):
    # Exercise actual subprocesses while keeping the application database out of this test.
    import os
    import signal

    from app.core import worker_supervisor
    from tests.core.logging_test_helpers import production_tls_environment

    source = """
import os,sys,time
from app.core.logging import configure_logging
import logging
configure_logging()
logging.getLogger("app.test").info("event=child_ready")
with open(sys.argv[1], "w"):
    pass
print("private untrusted process stdout", flush=True)
time.sleep(30)
"""
    monkeypatch.setenv("ENV", "PRODUCTION")
    for key, value in production_tls_environment().items():
        monkeypatch.setenv(key, value)
    output = io.StringIO()
    writer = log_transport.RecordWriter(output)
    monkeypatch.setattr(worker_supervisor, "enable_writer", lambda _: writer)
    real_spawn = asyncio.create_subprocess_exec
    children = []

    async def spawn(*args, **kwargs):
        # Keep the real supervisor's stdout pipe, child environment and lifecycle.
        ready = tmp_path / f"ready-{len(children)}"
        child = await real_spawn(sys.executable, "-c", source, str(ready), **kwargs)
        children.append((child, ready))
        return child

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def scenario():
        supervisor = worker_supervisor.WorkerSupervisor(
            "unused", name="metadata", poll_seconds=0.01
        )
        async with asyncio.timeout(10):
            await supervisor.start()
            while not children[0][1].exists():
                await asyncio.sleep(0.01)
            os.kill(children[0][0].pid, getattr(signal, sig))
            while len(children) < 2 or not children[1][1].exists():
                await asyncio.sleep(0.01)
            await supervisor.close()
        assert children[0][0].returncode == -getattr(signal, sig)
        assert children[1][0].returncode is not None

    asyncio.run(scenario())
    rows = [json.loads(line) for line in output.getvalue().splitlines()]
    assert [row["event"] for row in rows] == ["child_ready", "child_ready"]
    assert "private" not in output.getvalue()

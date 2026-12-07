"""Frame supervised stdout and serialize output for one Marketplace process tree."""

import asyncio
import atexit
import json
import os
import sys
from collections.abc import Callable
from io import UnsupportedOperation
from queue import Full, Queue
from threading import Event, Lock, Thread
from time import monotonic
from typing import TextIO

# All currently defined telemetry, including a bounded traceback, fits well below this limit.
MAX_FRAME_BYTES = 1024 * 1024
FRAME_ENV = "MARKETPLACE_SUPERVISED_LOG_TAG"
DRAIN_SECONDS = 2.0
QUEUE_DEPTH = 16


class RecordWriter:
    """One daemon owns the destination. A slow collector can backpressure workers."""

    def __init__(self, stream: TextIO) -> None:
        # Memory is bounded by the queue and the per-pipe reader limits.
        self.stream = stream
        try:
            self.fd = stream.fileno()
        except (AttributeError, UnsupportedOperation):
            self.fd = None
        self.queue: Queue[str | Event] = Queue(QUEUE_DEPTH)
        self.failed = Event()
        self.notice_sent = Event()
        self.notice_lock = Lock()
        Thread(target=self._write, name="marketplace-log-output", daemon=True).start()

    def _write(self) -> None:
        # Keep one writer even when the destination splits a line across OS writes.
        while True:
            item = self.queue.get()
            if isinstance(item, Event):
                item.set()
            elif not self.failed.is_set():
                try:
                    if self.fd is None:
                        self.stream.write(item)
                        self.stream.flush()
                    else:
                        # A stalled collector must not hold Python's stdout lock at interpreter exit.
                        pending = memoryview(item.encode("utf-8"))
                        while pending:
                            written = os.write(self.fd, pending)
                            if not written:
                                raise OSError("Log destination made no progress")
                            pending = pending[written:]
                except Exception:
                    # A partial write may have occurred. Never append another record to this sink.
                    self.failed.set()
                    self.report_loss()

    def report_loss(self) -> None:
        # A failed stderr sink must not block shutdown either. Report only once, without payloads.
        with self.notice_lock:
            if self.notice_sent.is_set():
                return
            self.notice_sent.set()

        def notice() -> None:
            try:
                os.write(
                    sys.stderr.fileno(),
                    b"Marketplace logging transport lost output or exceeded its drain deadline.\n",
                )
            except (AttributeError, OSError, ValueError):
                pass

        Thread(
            target=notice, name="marketplace-log-transport-notice", daemon=True
        ).start()

    def offer(self, line: str) -> None:
        # Parent event-loop callers may briefly wait for space, with a bounded failure path.
        try:
            if self.failed.is_set() or (
                len(line) > MAX_FRAME_BYTES // 4
                and len(line.encode("utf-8")) > MAX_FRAME_BYTES
            ):
                self.report_loss()
            else:
                self.queue.put(line, timeout=0.05)
        except Full:
            self.report_loss()

    async def forward(self, line: str, expired: Callable[[], bool]) -> None:
        # Child records backpressure their own pipe until the collector fails or the drain expires.
        while not self.failed.is_set() and not expired():
            try:
                self.queue.put_nowait(line)
                return
            except Full:
                await asyncio.sleep(0.01)
        self.report_loss()

    def flush(self) -> None:
        # The barrier acknowledges completed output, without joining a blocked daemon.
        barrier = Event()
        deadline = monotonic() + DRAIN_SECONDS
        try:
            self.queue.put(barrier, timeout=DRAIN_SECONDS)
        except Full:
            self.report_loss()
            return
        if not barrier.wait(max(0, deadline - monotonic())):
            self.report_loss()


_writer: RecordWriter | None = None


def enable_writer(stream: TextIO) -> RecordWriter:
    # Supervisors are started on the owning event loop before child output is admitted.
    global _writer
    if _writer is None:
        _writer = RecordWriter(stream)
        atexit.register(_writer.flush)
    return _writer


def write_parent_record(stream: TextIO, line: str) -> None:
    # Direct launches with independent stdout retain the existing synchronous path.
    if _writer is None or stream is not _writer.stream:
        stream.write(line)
        stream.flush()
    else:
        _writer.offer(line)


def _valid_json(line: str) -> bool:
    # Supervised production output must be one JSON object, without a second serialization.
    try:
        record = json.loads(line)
    except (ValueError, RecursionError):
        return False
    return (
        isinstance(record, dict)
        and {"timestamp", "event", "level", "logger"} <= record.keys()
    )


async def forward_worker_records(
    stream: asyncio.StreamReader,
    writer: RecordWriter,
    *,
    tag: str,
    production: bool,
    draining: Callable[[], bool],
) -> int:
    # The private per-spawn tag distinguishes formatter output from print() and startup chatter.
    prefix = tag.encode("ascii") + b" "
    rejected = 0
    oversized = False
    deadline = None

    def expired() -> bool:
        # Use one deadline for this entire drain, even if several records remain.
        nonlocal deadline
        if deadline is None and draining():
            deadline = monotonic() + DRAIN_SECONDS
        return deadline is not None and monotonic() >= deadline

    while True:
        try:
            raw = await stream.readuntil(b"\n")
        except asyncio.LimitOverrunError as error:
            # Discard the whole oversized line, never forward its tail as another record.
            if not oversized:
                rejected += 1
            oversized = True
            await stream.readexactly(error.consumed)
            continue
        except asyncio.IncompleteReadError as error:
            return rejected + int(bool(error.partial) and not oversized)
        if oversized:
            oversized = False
            continue
        if len(raw) > MAX_FRAME_BYTES or not raw.startswith(prefix):
            rejected += 1
            continue
        try:
            line = raw[len(prefix) :].decode("utf-8")
        except UnicodeDecodeError:
            rejected += 1
            continue
        if production and not _valid_json(line):
            rejected += 1
            continue
        await writer.forward(line, expired)

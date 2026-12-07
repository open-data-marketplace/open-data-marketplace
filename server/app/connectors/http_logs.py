"""Keep provider URLs, headers and diagnostics out of Source System HTTP logs."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_source_request: ContextVar[bool] = ContextVar("source_http_request", default=False)


class _SourceRequestLogs(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Library messages can carry provider cookies and URL query values.
        return not _source_request.get()


for _logger_name in (
    "httpx2",
    "httpcore2",
    "httpcore2.connection",
    "httpcore2.http11",
    "httpcore2.http2",
    "httpcore2.proxy",
    "httpcore2.socks_proxy",
):
    logging.getLogger(_logger_name).addFilter(_SourceRequestLogs())


@contextmanager
def private_source_http_logs() -> Iterator[None]:
    # Suppress the transport's records only for the current Source System request.
    token = _source_request.set(True)
    try:
        yield
    finally:
        _source_request.reset(token)

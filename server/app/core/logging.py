"""Render safe operational logs for Marketplace serving and metadata processes."""

import json
import logging
import os
import re
import sys
import traceback
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from itertools import islice
from math import isfinite
from typing import cast

import structlog
from structlog.contextvars import merge_contextvars
from structlog.dev import ConsoleRenderer
from structlog.processors import JSONRenderer
from structlog.typing import EventDict
from uvicorn.logging import AccessFormatter, DefaultFormatter

from app.core.config import application_environment, application_log_level
from app.core.log_storage import log_storage, report_storage_failure
from app.core.log_transport import FRAME_ENV, write_parent_record

REQUEST_LINE = re.compile(
    r"\b(?:GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS)\s+(\S+)\s+HTTP/"
)


ACCESS_RECEIPT = re.compile(r'"([A-Z]+) \S+ HTTP/[^"]+" ([1-5][0-9]{2})$')


class OidcCallbackAccessFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Suppress the entire access receipt, including success, errors and trailing-slash redirects.
        # Sanitized callback diagnostics use a separate application logger and remain available.
        if isinstance(record.args, tuple) and len(record.args) == 5:
            target = record.args[2]
        else:
            # Only inspect preformatted strings. Unknown message arguments stay unexpanded.
            match = REQUEST_LINE.search(record.msg) if type(record.msg) is str else None
            target = match.group(1) if match else None
        if not isinstance(target, str):
            return True
        path = target.partition("?")[0].rstrip("/")
        return not path.endswith("/auth/oidc/callback")


def configure_callback_logging() -> None:
    # Install on the emitting logger so custom handlers and propagated access logs are covered too.
    production = application_environment() == "PRODUCTION"
    logger = logging.getLogger("uvicorn.access")
    existing = [
        entry for entry in logger.filters if isinstance(entry, OidcCallbackAccessFilter)
    ]
    if production and not existing:
        logger.addFilter(OidcCallbackAccessFilter())
    elif not production:
        for entry in existing:
            logger.removeFilter(entry)


# Keep routine server diagnostics recognizable while omitting unreviewed text and arguments.
_UVICORN_MESSAGES = {
    "Started server process [%d]": "server.started",
    "Finished server process [%d]": "server.stopped",
    "Waiting for application startup.": "server.startup_waiting",
    "Application startup complete.": "server.startup_completed",
    "Application startup failed. Exiting.": "server.startup_failed",
    "Waiting for application shutdown.": "server.shutdown_waiting",
    "Application shutdown complete.": "server.shutdown_completed",
    "Application shutdown failed. Exiting.": "server.shutdown_failed",
    "Shutting down": "server.shutting_down",
    "Exception in ASGI application\n": "server.asgi_failed",
    "Invalid HTTP request received.": "server.invalid_http_request",
    "Uvicorn running on %s://%s:%d (Press CTRL+C to quit)": "server.listening",
}
_APPLICATION_MESSAGES = {
    "Connection test failed": "Connection test failed",
    "Could not retain Data Issue supporting evidence": "Could not retain Data Issue supporting evidence",
    "Could not retain Data Issue verification evidence": "Could not retain Data Issue verification evidence",
    "Could not retrieve Data Issue supporting evidence": "Could not retrieve Data Issue supporting evidence",
    "Additional trusted CA certificates configured: %d": "tls.additional_cas_configured",
    "Source sync run %s failed (%s)": "source_sync_failed",
    "Sync worker could not claim run %s": "source_sync_claim_failed",
    "Marketplace MCP request denied tool=%s scope=%s correlation_id=%s status=%s": "mcp.request_denied",
    "Marketplace MCP request failed tool=%s correlation_id=%s principal_id=%s scope=%s error_category=%s": "mcp.request_failed",
    "Marketplace MCP request completed tool=%s correlation_id=%s principal_id=%s scope=%s duration_ms=%d result_count=%d": "mcp.request_completed",
}
_EVENT_NAME = re.compile(r"[a-z][a-z0-9_.]{0,79}\Z")
_LEGACY_EVENT = re.compile(r"event=([a-z][a-z0-9_.]{0,79})(?: |$)")
_METHODS = frozenset(
    {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "CONNECT", "TRACE"}
)
# These two producers own the nested counters and bounded activity intervals.
_TELEMETRY_FIELDS = {
    "scan_telemetry": frozenset(
        (
            "version run_id role captured_at coordination status worker_seconds resources "
            "queue_seconds execution_seconds phases remote database assets application_batches comparison"
        ).split()
    ),
    "scan_worker_activity": frozenset(
        (
            "child_id source_id attempt runnable_wait_upper_seconds version trace run_id pid "
            "role anchor sequence terminal intervals"
        ).split()
    ),
}
_COMPONENTS = frozenset({"api", "worker", "scheduler"})
_console_renderer = ConsoleRenderer(colors=False)
_json_renderer = JSONRenderer(allow_nan=False, default=None)


def _http_fields(method: object, status: object) -> dict[str, object]:
    # Keep the useful parts of receipts while dropping request targets and peer addresses.
    fields: dict[str, object] = {}
    if type(method) is str and method in _METHODS:
        fields["method"] = method
    if type(status) is int and 100 <= status <= 599:
        fields["status"] = status
    return fields


def _foreign_event(record: logging.LogRecord, args: object) -> dict[str, object]:
    # Use templates before interpolation. Library arguments can contain URLs, SQL and credentials.
    message = record.msg if type(record.msg) is str else ""
    name = record.name
    values = args if type(args) is tuple else ()
    if name == "uvicorn.access":
        fields: dict[str, object] = {"event": "server.access"}
        if len(values) == 5:
            fields.update(_http_fields(values[1], values[4]))
        elif match := ACCESS_RECEIPT.search(message):
            fields.update(_http_fields(match[1], int(match[2])))
        return fields
    if (
        name in {"httpx", "httpx2"}
        and message == 'HTTP Request: %s %s "%s %d %s"'
        and len(values) == 5
    ):
        return {"event": "http_client.response", **_http_fields(values[0], values[3])}
    if name == "uvicorn.error":
        fields = {"event": _UVICORN_MESSAGES.get(message, "server.diagnostic")}
        if (
            message == "Uvicorn running on %s://%s:%d (Press CTRL+C to quit)"
            and len(values) == 3
            and type(values[2]) is int
        ):
            fields["port"] = values[2]
        return fields
    if (
        name == "app.unity_catalog.sql_warehouse.client"
        and message == "unity.sql_statement"
    ):
        # Only the warehouse transport can emit this receipt; query text and arbitrary extras are excluded.
        fields = {"event": "unity.sql_statement", "adapter": "databricks_sql_warehouse"}
        identifier = getattr(record, "statement_id", None)
        if type(identifier) is str and re.fullmatch(r"[A-Za-z0-9-]{1,128}", identifier):
            fields["statement_id"] = identifier
        for key in ("submitted_at", "completed_at"):
            value = getattr(record, key, None)
            if type(value) is str and re.fullmatch(r"[0-9T:.+Z-]{19,40}", value):
                fields[key] = value
        if type(succeeded := getattr(record, "succeeded", None)) is bool:
            fields["succeeded"] = succeeded
        return fields
    if name.startswith(("app.", "scripts.")) or name == "__main__":
        fields = {"event": _APPLICATION_MESSAGES.get(message, "application.diagnostic")}
        if match := _LEGACY_EVENT.match(message):
            fields["event"] = match[1]
            # Preserve the existing bounded telemetry payloads from their designated producer.
            if (
                name == "app.source_systems.telemetry"
                and match[1] in _TELEMETRY_FIELDS
                and message == f"event={match[1]} %s"
            ):
                payload = getattr(record, match[1], None)
                if type(payload) is dict:
                    fields[match[1]] = {
                        key: value
                        for key, value in payload.items()
                        if key in _TELEMETRY_FIELDS[match[1]]
                    }
        elif (
            name == "app.core.worker_supervisor"
            and values
            and values[0] in {"metadata", "ai_mapping"}
        ):
            for suffix in ("started", "start_failed", "exited", "shutdown_timeout"):
                if message.split(" ", 1)[0] == f"event=%s_worker_{suffix}":
                    return {"event": f"{values[0]}_worker_{suffix}"}
        return fields
    return {"event": "library.diagnostic"}


def _exception_frames(value: object) -> tuple[list[dict[str, object]], bool]:
    # Preserve the causal path and stack locations without accessing source, locals or exception messages.
    error = value if isinstance(value, BaseException) else None
    if value is True:
        error = sys.exc_info()[1]
    elif (
        isinstance(value, tuple)
        and len(value) == 3
        and isinstance(value[1], BaseException)
    ):
        error = value[1]
    stack = (
        value[2]
        if isinstance(value, tuple) and len(value) == 3
        else error.__traceback__
        if error is not None
        else None
    )
    chain: list[dict[str, object]] = []
    seen: set[int] = set()
    relationship = "raised"
    truncated = False
    while error is not None and id(error) not in seen and len(chain) < 8:
        seen.add(id(error))
        frames = [
            {
                "file": os.path.basename(frame.f_code.co_filename),
                "function": frame.f_code.co_name,
                "line": line,
            }
            for frame, line in islice(traceback.walk_tb(stack), 129)
        ]
        truncated |= len(frames) > 128
        chain.append(
            {
                "type": type(error).__name__,
                "relationship": relationship,
                "frames": frames[:128],
            }
        )
        relationship = "cause" if error.__cause__ is not None else "context"
        error = error.__cause__ or (
            None if error.__suppress_context__ else error.__context__
        )
        stack = error.__traceback__ if error is not None else None
    return chain, truncated or error is not None


_REPORTED_HTTP_EXCEPTION = "_marketplace_reported_http_exception"
_HTTP_OUTCOMES = {"success", "redirect", "client_error", "server_error", "interrupted"}
_HTTP_ROUTES = {"static", "mcp", "early_denial", "unmatched", "untemplated"}
_ROUTE_TEMPLATE = re.compile(r"/[a-zA-Z0-9_./:{}-]{0,199}")
_REQUEST_ID = re.compile(r"[0-9a-f]{32}")
_SCAN_WORKER_ID = re.compile(r"(?:scanner|catalog|heartbeat|recovery):[1-9][0-9]{0,9}")


def mark_http_exception_reported(error: Exception) -> None:
    # Record that the HTTP boundary already emitted this specific exception's traceback.
    error.__dict__[_REPORTED_HTTP_EXCEPTION] = True


def _keep_uvicorn_error(record: logging.LogRecord) -> bool:
    # Uvicorn re-logs the same exception object with exc_info after Starlette re-raises.
    error = record.exc_info[1] if record.exc_info else None
    return error is None or not error.__dict__.pop(_REPORTED_HTTP_EXCEPTION, False)


def configure_http_logging() -> None:
    # Keep independent custom handlers intact. The native formatter's access path is disabled.
    logging.getLogger("uvicorn.access").propagate = False
    logging.getLogger("uvicorn.error").addFilter(_keep_uvicorn_error)


def _project_http_fields(event: EventDict, fields: EventDict) -> None:
    # Only registered HTTP diagnostics may project route/status fields into the safe output.
    route = event.get("route")
    fields["route"] = (
        route
        if type(route) is str
        and (route in _HTTP_ROUTES or _ROUTE_TEMPLATE.fullmatch(route))
        else "untemplated"
    )
    method = event.get("method")
    fields["method"] = method if type(method) is str and method in _METHODS else "OTHER"
    if type(status := event.get("status_code")) is int and 100 <= status <= 599:
        fields["status_code"] = status
    if type(duration := event.get("duration_ms")) is float and 0 <= duration < float(
        "inf"
    ):
        fields["duration_ms"] = duration
    if type(outcome := event.get("outcome")) is str and outcome in _HTTP_OUTCOMES:
        fields["outcome"] = outcome
    if type(error_type := event.get("error_type")) is str and error_type.isidentifier():
        fields["error_type"] = error_type[:80]


_MCP_TOOL_EVENTS = {
    "mcp.tool_started",
    "mcp.tool_completed",
    "mcp.tool_rejected",
    "mcp.tool_failed",
    "mcp.tool_interrupted",
}
_MCP_TOOL_NAME = re.compile(r"[a-z][a-z0-9_]{0,79}")
_MCP_REASON_CODES = {
    "unknown_tool",
    "invalid_arguments",
    "authentication_required",
    "forbidden",
    "business_rejection",
    "tool_error_result",
}


def _project_mcp_fields(event: EventDict, fields: EventDict) -> None:
    # Project only controlled metadata from the Marketplace tool boundary.
    fields["mcp_operation"] = "tool"
    if type(name := event.get("tool_name")) is str and _MCP_TOOL_NAME.fullmatch(name):
        fields["tool_name"] = name
    if type(duration := event.get("duration_ms")) is float and 0 <= duration < float(
        "inf"
    ):
        fields["duration_ms"] = round(duration, 3)
    if type(outcome := event.get("outcome")) is str and outcome in {
        "success",
        "rejected",
        "failed",
        "interrupted",
    }:
        fields["outcome"] = outcome
    if type(reason := event.get("reason_code")) is str and reason in _MCP_REASON_CODES:
        fields["reason_code"] = reason
    if type(error_type := event.get("error_type")) is str and error_type.isidentifier():
        fields["error_type"] = error_type[:80]

    if type(receipt := event.get("mcp_receipt_id")) is str and _REQUEST_ID.fullmatch(
        receipt
    ):
        fields["mcp_receipt_id"] = receipt
    trace = event.get("mcp_trace")
    if isinstance(trace, SafeExceptionEvidence):
        fields["exception_chain"] = trace.frames
        if trace.truncated:
            fields["exception_truncated"] = True


_SCAN_EVENTS = frozenset(
    {
        "scan.queued",
        "scan.started",
        "scan.resumed",
        "scan.progress",
        "scan.batch_completed",
        "scan.retry_scheduled",
        "scan.interrupted",
        "scan.finalization_started",
        "scan.completed",
        "scan.failed",
        "scan.failure_persistence_error",
        "scan.claim_error",
        "scan.heartbeat_error",
        "scan.quality_mapping_unresolved",
    }
)
_SCAN_LABEL = re.compile(r"[a-zA-Z0-9_]{1,64}")


@dataclass(frozen=True)
class SafeExceptionEvidence:
    # Logs can retain stack locations without keeping a driver error object in a raw LogRecord.
    frames: list[dict[str, object]]
    truncated: bool


def safe_exception_evidence(error: BaseException) -> SafeExceptionEvidence:
    # Share Phase 1A's frame extraction for worker logs and independent handlers.
    return SafeExceptionEvidence(*_exception_frames(error))


def _project_scan_fields(
    event: EventDict, fields: EventDict, record: logging.LogRecord
) -> None:
    # Accept approved fields only from the scan emitter. Never format a record's arbitrary extras.
    payload = getattr(record, "scan_fields", None)
    if (
        record.name != "app.source_systems.scan_logging"
        or type(payload) is not dict
        or record.msg not in _SCAN_EVENTS
    ):
        return
    fields["event"] = record.msg
    for key in ("status", "phase", "reason_code", "retry_kind", "error_type"):
        value = payload.get(key)
        if type(value) is str and _SCAN_LABEL.fullmatch(value):
            fields[key] = value
    for key in (
        "assets_observed",
        "assets_committed",
        "assets_created",
        "assets_updated",
        "assets_unchanged",
        "transaction_attempt",
        "provider_attempt",
    ):
        value = payload.get(key)
        if type(value) is int and 0 <= value < 2**63:
            fields[key] = value
    for key in ("duration_ms", "delay_ms", "assets_per_second"):
        value = payload.get(key)
        if (
            (type(value) is int or type(value) is float)
            and 0 <= value < 2**63
            and isfinite(value)
        ):
            fields[key] = round(value, 3)
    if record.msg == "scan.quality_mapping_unresolved":
        # Quality exclusions expose bounded physical identifiers, never provider payloads.
        for key, limit in {
            "provider": 64,
            "external_check_id": 255,
            "datasource_id": 255,
            "dataset_id": 255,
            "catalog_name": 255,
            "database_name": 255,
            "table_name": 255,
            "column_name": 255,
            "expected_qualified_name": 2048,
            "required_asset_type": 64,
        }.items():
            value = payload.get(key)
            if (
                type(value) is str
                and 0 < len(value) <= limit
                and value.strip()
                and value.isprintable()
            ):
                fields[key] = value
        for key in (
            "target_source_system_id",
            "table_match_count",
            "subject_match_count",
        ):
            value = payload.get(key)
            if type(value) is int and 0 <= value < 2**63:
                fields[key] = value
    # A transaction owner can log detached IDs for a run outside the active worker scope.
    for key in ("correlation_id", "scan_job_id", "source_system_id"):
        if key in payload:
            event[key] = payload[key]
    trace = getattr(record, "scan_trace", None)
    if isinstance(trace, SafeExceptionEvidence):
        fields["exception_chain"] = trace.frames
        if trace.truncated:
            fields["exception_truncated"] = True


def _render_record(mode: str, _logger: object, method: str, event: EventDict) -> str:
    # Both renderers receive the same safe projection, including the exception chain.
    record: logging.LogRecord = event["_record"]
    structured = event["_from_structlog"]
    fields: EventDict = {
        "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
        "level": record.levelname.lower(),
        "logger": record.name,
    }
    if structured:
        name = event.get("event")
        fields["event"] = (
            name
            if type(name) is str and _EVENT_NAME.fullmatch(name)
            else "application.diagnostic"
        )
        component = event.get("component")
        if type(component) is str and component in _COMPONENTS:
            fields["component"] = component
    else:
        fields.update(_foreign_event(record, event.get("positional_args")))
    _project_scan_fields(event, fields, record)
    if type(
        correlation_id := event.get("correlation_id")
    ) is str and _REQUEST_ID.fullmatch(correlation_id):
        fields["correlation_id"] = correlation_id
        # Only bounded opaque identifiers belong in the scan context projection.
        worker_id = event.get("worker_id")
        if type(worker_id) is str and _SCAN_WORKER_ID.fullmatch(worker_id):
            fields["worker_id"] = worker_id
        if "worker_id" in fields or fields["event"] in _SCAN_EVENTS:
            for key in (
                "scan_job_id",
                "source_system_id",
                "catalog_work_id",
                "execution_generation",
            ):
                value = event.get(key)
                if type(value) is int and 0 < value < 2**63:
                    fields[key] = value
    if structured and fields["event"] in {
        "http.request_completed",
        "http.request_failed",
    }:
        _project_http_fields(event, fields)
    if type(
        invocation := event.get("mcp_invocation_id")
    ) is str and _REQUEST_ID.fullmatch(invocation):
        fields["mcp_invocation_id"] = invocation
    if (
        structured
        and record.name == "app.mcp.transport"
        and fields["event"] in _MCP_TOOL_EVENTS
    ):
        _project_mcp_fields(event, fields)
    # Uvicorn bind errors can arrive as the message object without an exc_info flag.
    error = event.get("exc_info") or (
        record.msg if isinstance(record.msg, BaseException) else None
    )
    chain, truncated = _exception_frames(error)
    if chain:
        fields["exception_chain"] = chain
    if truncated:
        fields["exception_truncated"] = True
    if mode == "PRODUCTION":
        # The default stdlib JSON serializer returns text for the stream handler.
        return cast(str, _json_renderer(None, method, fields))
    for key in _TELEMETRY_FIELDS:
        if key in fields:
            # Keep local console files readable by the existing benchmark evidence collector.
            payload = fields.pop(key)
            return f"{_console_renderer(None, method, fields)} event={key} {json.dumps(payload, separators=(',', ':'), allow_nan=False)}"
    return _console_renderer(None, method, fields)


class _SafeStreamHandler(logging.StreamHandler):
    marketplace_mode: str | None = None

    def __init__(self) -> None:
        # Keep persistence coupled to the sanitized console output.
        super().__init__(sys.__stdout__)
        self.storage = log_storage()

    def emit(self, record: logging.LogRecord) -> None:
        # Tag only formatter-produced records. The supervisor strips this private framing.
        try:
            line = self.format(record) + self.terminator
            tag = os.getenv(FRAME_ENV)
            write_parent_record(self.stream, f"{tag} {line}" if tag else line)
        except Exception:
            self.handleError(record)
            return
        try:
            self.storage.write(line)
        except Exception:
            report_storage_failure()

    def handleError(self, record: logging.LogRecord) -> None:
        # Stdlib error reporting would print the original, potentially sensitive message and args.
        try:
            sys.stderr.write("Marketplace logging could not emit a record.\n")
        except Exception:
            pass


def configure_logging() -> None:
    # Preserve other handlers, including pytest capture, while owning one production output stream.
    mode = application_environment()
    level = application_log_level()
    configure_callback_logging()
    root = logging.getLogger()
    handler = next(
        (item for item in root.handlers if isinstance(item, _SafeStreamHandler)), None
    )
    install_handler = handler is None
    if handler is None:
        handler = _SafeStreamHandler()
        structlog.configure(
            processors=[
                structlog.stdlib.filter_by_level,
                structlog.contextvars.merge_contextvars,
                structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
            ],
            logger_factory=structlog.stdlib.LoggerFactory(),
            wrapper_class=structlog.stdlib.BoundLogger,
            cache_logger_on_first_use=True,
        )
    if handler.marketplace_mode != mode:
        handler.setFormatter(
            structlog.stdlib.ProcessorFormatter(
                processors=[partial(_render_record, mode)],
                foreign_pre_chain=[merge_contextvars],
                use_get_message=False,
                pass_foreign_args=True,
            )
        )
        handler.marketplace_mode = mode
    if install_handler:
        root.setLevel(logging.INFO)
        root.addHandler(handler)
    for namespace in ("app", "scripts", "__main__"):
        logging.getLogger(namespace).setLevel(level)
    # FastMCP installs raw stderr handlers at import. Route SDK messages and traces
    # through the same safe formatter, preserving custom handlers on other loggers.
    sdk_logger = logging.getLogger("fastmcp")
    for existing in sdk_logger.handlers[:]:
        if (
            type(existing) is logging.StreamHandler
            or type(existing).__module__ == "rich.logging"
        ):
            sdk_logger.removeHandler(existing)
    sdk_logger.propagate = True
    # Replace only Uvicorn's stock formatters so explicit custom sinks retain their ownership.
    for namespace in ("uvicorn", "uvicorn.error", "uvicorn.access", "uvicorn.asgi"):
        logger = logging.getLogger(namespace)
        for existing in logger.handlers[:]:
            if type(existing.formatter) in (DefaultFormatter, AccessFormatter):
                logger.removeHandler(existing)
                logger.propagate = True
        logger.setLevel(level)


def configure_native_uvicorn_logging() -> bool:
    # Native CLI serving children configure before lifespan, including when lifespan is disabled.
    if any(
        type(handler.formatter) is DefaultFormatter
        for handler in logging.getLogger("uvicorn").handlers
    ):
        configure_logging()
        return True
    return False

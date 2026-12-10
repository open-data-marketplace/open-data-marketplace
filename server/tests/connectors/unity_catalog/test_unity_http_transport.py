"""Failure boundaries for the pooled source transport; these are not network speed benchmarks."""

import json
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import httpx2 as httpx
import pytest

from app.connectors.errors import (
    ConnectorCancelledError,
    ConnectorConfigurationError,
    ConnectorConnectionError,
    ConnectorDiscoveryError,
    ConnectorPermissionError,
)
from app.core.config import UnityCatalogHttpSettings
from app.source_systems.telemetry import measure_scan
from app.unity_catalog.connector.client import (
    PageTokenRejected,
    UnityCatalogRestClient,
)


def make_client(handler, **settings):
    # Synthetic network behavior still exercises the actual HTTP client, limits and response lifecycle.
    return UnityCatalogRestClient(
        "source.example",
        443,
        "synthetic-private-token",
        timeout_seconds=10,
        transport=httpx.MockTransport(handler),
        settings=UnityCatalogHttpSettings(**settings),
    )


@pytest.mark.parametrize(
    ("operation", "durable"),
    [
        ("catalogs", False),
        ("schemas", False),
        ("tables", False),
        ("catalogs", True),
        ("schemas", True),
        ("tables", True),
        ("volumes", True),
    ],
)
def test_browse_only_inventory_is_requested_on_every_page(operation, durable):
    # A metadata-only principal must see browseable objects even after an empty continuation page.
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.params.get("include_browse") != "true":
            return httpx.Response(403)
        if "page_token" not in request.url.params:
            return httpx.Response(200, json={"next_page_token": "next"})
        return httpx.Response(
            200, json={operation: [{"name": "visible", "browse_only": True}]}
        )

    rest = make_client(handler)
    try:
        if durable:
            rows, following = rest.read_page(operation, catalog="main", schema="sales")
            assert rows == [] and following == "next"
            rows, following = rest.read_page(
                operation, catalog="main", schema="sales", token=following
            )
            assert following is None
        elif operation == "catalogs":
            rows = list(rest.list_catalogs())
        elif operation == "schemas":
            rows = list(rest.list_schemas("main"))
        else:
            rows = list(rest.list_tables("main", "sales", include_columns=True))
        assert rows == [{"name": "visible", "browse_only": True}]
        assert len(requests) == 2
        assert all(request.method == "GET" for request in requests)
        assert requests[1].url.params["page_token"] == "next"
    finally:
        rest.close()


@pytest.mark.parametrize("operation", ["table", "volume"])
def test_browse_only_detail_requests_do_not_require_data_read_privileges(operation):
    # Optional detail collection must use the same metadata-only authority as inventory.
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.params.get("include_browse") != "true":
            return httpx.Response(403)
        return httpx.Response(200, json={"name": "visible", "browse_only": True})

    rest = make_client(handler)
    try:
        if operation == "table":
            assert rest.get_table("main.sales.visible") == {
                "name": "visible",
                "browse_only": True,
            }
        else:
            assert rest.volume_location(("main", "sales", "visible")) is None
        assert len(requests) == 1 and requests[0].method == "GET"
    finally:
        rest.close()


def test_browse_permission_failure_is_not_retried_with_broader_access():
    # A denied metadata request remains an explicit permission error, not an empty successful scan.
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(403)

    rest = make_client(handler)
    try:
        with pytest.raises(ConnectorPermissionError):
            rest.read_page("tables", catalog="main", schema="sales")
        assert len(requests) == 1
        assert requests[0].url.params["include_browse"] == "true"
    finally:
        rest.close()


@pytest.mark.parametrize("status", [400, 410])
def test_durable_read_page_reports_rejected_continuation_without_leaking_token(status):
    # Rejected continuations restart an epoch; provider bodies and raw tokens remain outside telemetry.
    requests = []

    def handler(request):
        # Observe the actual table-page contract rather than mocking normalized discovery output.
        requests.append(request)
        return httpx.Response(status, json={"message": "private-provider-message"})

    rest = make_client(handler)
    with measure_scan(10) as measured, pytest.raises(PageTokenRejected):
        rest.read_page(
            "tables", catalog="main", schema="sales", token="private-continuation"
        )
    rest.close()
    assert len(requests) == 1 and requests[0].url.params["max_results"] == "50"
    assert measured.requests["tables"].status_codes == {str(status): 1}
    assert "private" not in json.dumps(measured.snapshot())


def test_initial_request_configuration_failure_is_not_a_token_restart():
    # A genuinely invalid initial configuration must not consume multiple enumeration epochs.
    rest = make_client(lambda request: httpx.Response(400))
    with pytest.raises(ConnectorConfigurationError):
        rest.read_page("catalogs")
    rest.close()


def test_retry_after_dates_and_transient_statuses_are_counted(monkeypatch):
    # A bounded safe-read retry honors both provider delay formats and reports every attempt.
    calls = []
    replies = iter(
        [
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(
                503,
                headers={
                    "Retry-After": format_datetime(
                        datetime.now(UTC) + timedelta(seconds=3)
                    )
                },
            ),
            httpx.Response(200, json={"catalogs": []}),
        ]
    )

    def handler(request):
        # No successful iterator is substituted for provider pagination or status handling.
        calls.append(request)
        return next(replies)

    rest = make_client(handler)
    delays = []
    # Retry timing now also distinguishes provider cooldown from transport backoff.
    monkeypatch.setattr(
        rest, "_wait", lambda delay, deadline, **_options: delays.append(delay)
    )
    with measure_scan(1) as measured:
        assert list(rest.list_catalogs()) == []
    rest.close()
    assert len(calls) == 3 and delays[0] == 0 and 0 < delays[1] <= 3
    metric = measured.requests["catalogs"]
    assert metric.requests == 3 and metric.retries == 2
    assert metric.status_codes == {"429": 1, "503": 1, "200": 1}


def test_excessive_retry_after_fails_without_retrying_early():
    # A delay outside the configured budget cannot be shortened to send an unauthorized early retry.
    calls = []

    def handler(request):
        # Provider rate limiting remains authoritative even when another request might succeed.
        calls.append(request)
        return httpx.Response(
            429, headers={"Retry-After": "3600"}, content="private provider details"
        )

    rest = make_client(handler)
    with pytest.raises(ConnectorConnectionError):
        list(rest.list_catalogs())
    assert len(calls) == 1
    rest.close()


def test_transient_transport_retry_is_bounded_and_sanitized(monkeypatch):
    # Network failures retry only within the same request budget and never surface endpoint details.
    calls = []

    def failed(request):
        # Every attempted connection fails, proving the configured attempt ceiling rather than success alone.
        calls.append(request)
        raise httpx.ConnectError("synthetic-private-token hidden pagination token")

    rest = make_client(failed, max_attempts=3)
    delays = []
    # Capture the bounded delays while accepting their coordination attribution.
    monkeypatch.setattr(
        rest, "_wait", lambda delay, deadline, **_options: delays.append(delay)
    )
    with pytest.raises(ConnectorConnectionError) as error:
        list(rest.list_catalogs())
    assert len(calls) == 3 and delays == [0.25, 0.5]
    assert "private" not in str(error.value)
    rest.close()


def test_comment_writes_never_retry():
    # An ambiguous write outcome must not execute a demo SQL statement twice.
    calls = []

    def unavailable(request):
        # Retain the actual POST method while returning a normally retryable read failure.
        calls.append(request.method)
        return httpx.Response(503)

    rest = make_client(unavailable)
    with pytest.raises(ConnectorConnectionError):
        rest.execute_comment_statement(
            "warehouse", "COMMENT ON CATALOG `demo` IS 'Synthetic'"
        )
    assert calls == ["POST"]
    rest.close()


class Chunks(httpx.SyncByteStream):
    def __init__(self, values, before_chunk=None):
        # A controlled streaming response proves that limits are checked before accepting the complete JSON body.
        self.values = values
        self.before_chunk = before_chunk
        self.closed = False

    def __iter__(self):
        # Optional transitions reproduce slow trickles and cancellation between received chunks.
        for position, value in enumerate(self.values):
            if self.before_chunk is not None:
                self.before_chunk(position)
            yield value

    def close(self):
        # Error and cancellation paths must release pooled response resources.
        self.closed = True


@pytest.mark.parametrize("declared", [False, True])
def test_oversize_metadata_fails_and_closes_response(declared):
    # Neither a misleading Content-Length nor an unbounded chunked body can silently truncate inventory.
    stream = Chunks([b"x" * 700, b"y" * 700])
    rest = make_client(
        lambda request: httpx.Response(
            200, headers={"Content-Length": "1400"} if declared else {}, stream=stream
        ),
        max_response_bytes=1024,
    )
    with pytest.raises(ConnectorDiscoveryError):
        list(rest.list_catalogs())
    assert stream.closed
    rest.close()


def test_request_budget_rejects_slow_trickle(monkeypatch):
    # Continuing to deliver bytes cannot keep a request alive indefinitely after its logical deadline.
    clock = [0.0]

    def transition(position):
        # The second chunk arrives after the complete logical request/retry budget expired.
        if position:
            clock[0] = 11.0

    stream = Chunks([b'{"catalogs":', b"[]}"], transition)
    rest = make_client(lambda request: httpx.Response(200, stream=stream))
    monkeypatch.setattr(
        "app.unity_catalog.connector.client.monotonic", lambda: clock[0]
    )
    with pytest.raises(ConnectorConnectionError):
        list(rest.list_catalogs())
    assert stream.closed
    rest.close()


def test_cancel_during_backoff_stops_before_another_request():
    # Cancellation stays prompt while waiting for provider recovery and cannot masquerade as an empty success.
    calls = []

    def throttled(request):
        # The first reply triggers backoff, then the external cancellation probe revokes continuation.
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": "1"})

    rest = make_client(throttled)
    rest._is_cancelled = lambda: bool(calls)
    with pytest.raises(ConnectorCancelledError):
        list(rest.list_catalogs())
    assert len(calls) == 1
    rest.close()


@pytest.mark.parametrize("limit", [0, 1, 50, 51, 100, True, -1])
def test_table_page_size_uses_provider_valid_limits(limit):
    # Table pagination has a different contract from catalog/schema pages.
    requests = []

    def tables(request):
        # The fixture records the actual wire parameter rather than a mocked list call.
        requests.append(request)
        return httpx.Response(200, json={"tables": []})

    rest = make_client(tables)
    if isinstance(limit, bool) or not 0 <= limit <= 50:
        with pytest.raises(ConnectorConfigurationError):
            list(
                rest.list_tables(
                    "main", "sales", include_columns=True, max_results=limit
                )
            )
        assert not requests
    else:
        assert (
            list(
                rest.list_tables(
                    "main", "sales", include_columns=True, max_results=limit
                )
            )
            == []
        )
        assert requests[0].url.params["max_results"] == str(limit)
    rest.close()


def test_pagination_tokens_and_credentials_are_absent_from_logs(caplog):
    # One bounded structured summary replaces URL-bearing library logs for this source call only.
    caplog.set_level("INFO")
    pages = iter(
        [
            {"catalogs": [], "next_page_token": "synthetic-private-page-token"},
            {"catalogs": []},
        ]
    )
    rest = make_client(lambda request: httpx.Response(200, json=next(pages)))
    pool = rest._transport
    with measure_scan(77) as measurement:
        assert list(rest.list_catalogs()) == []
    assert pool is rest._transport
    rest.close()
    assert pool.is_closed
    records = [record for record in caplog.records if hasattr(record, "scan_telemetry")]
    assert len(records) == 1
    serialized = json.dumps(measurement.snapshot()) + caplog.text
    assert "synthetic-private" not in serialized and "source.example" not in serialized
    assert measurement.requests["catalogs"].requests == 2
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200))
    ) as unrelated:
        unrelated.get("https://public-probe.example/")
    assert "public-probe.example" in caplog.text


def test_real_http_keepalive_reuses_connection_and_closes_pool(caplog):
    # A local HTTP/1.1 server proves actual connection reuse rather than merely reusing a mocked Client object.
    caplog.set_level("DEBUG")
    peers = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            # The disposable provider never prints URLs or pagination parameters.
            pass

        def do_GET(self):
            # Exact content length allows the real transport to retain this socket between catalog pages.
            peers.append(self.client_address)
            body = json.dumps(
                {
                    "catalogs": [],
                    **({"next_page_token": "second"} if len(peers) == 1 else {}),
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header(
                "Set-Cookie", "synthetic-private-cookie=opaque-private-value"
            )
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    rest = UnityCatalogRestClient(
        "127.0.0.1",
        server.server_port,
        "",
        timeout_seconds=3,
        protocol="http",
        authentication="none",
    )
    try:
        assert list(rest.list_catalogs()) == []
        assert len(peers) == 2 and peers[0] == peers[1]
    finally:
        rest.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert rest._transport.is_closed
    assert (
        "opaque-private-value" not in caplog.text
        and "synthetic-private-cookie" not in caplog.text
    )


@pytest.mark.parametrize(
    "status,code",
    [
        (401, "authentication_failed"),
        (403, "permission_denied"),
        (408, "request_timeout"),
        (429, "rate_limited"),
        (504, "request_timeout"),
        (503, "service_unavailable"),
    ],
)
def test_failure_categories_survive_transport_without_provider_content(status, code):
    # Fixed exception categories drive durable guidance; source response text and tokens never escape.
    from app.connectors.errors import ConnectorError
    from app.source_systems.scan_diagnostics import exception_code

    rest = make_client(
        lambda _request: httpx.Response(
            status, content="private-token private-catalog"
        ),
        max_attempts=1,
    )
    try:
        with pytest.raises(ConnectorError) as caught:
            list(rest.list_catalogs())
        assert exception_code(caught.value) == code
        assert "private-" not in str(caught.value)
    finally:
        rest.close()


def test_socket_timeout_is_distinct_from_unreachable_endpoint():
    # A timeout gives operators timeout-specific advice rather than a generic connectivity diagnosis.
    from app.connectors.errors import ConnectorTimeoutError

    def timeout(_request):
        # Use the real transport exception boundary, including its private failure detail.
        raise httpx.ReadTimeout("private-token private-host")

    rest = make_client(timeout, max_attempts=1)
    try:
        with pytest.raises(ConnectorTimeoutError) as caught:
            list(rest.list_catalogs())
        assert caught.value.error_code == "request_timeout"
        assert "private-" not in str(caught.value)
    finally:
        rest.close()


def test_service_backoff_is_not_misreported_as_rate_limiting():
    # A 503 Retry-After response proves source unavailability, not a 429 quota failure.
    from app.connectors.errors import ConnectorServiceUnavailableError

    rest = make_client(
        lambda _request: httpx.Response(503, headers={"Retry-After": "3600"})
    )
    try:
        with pytest.raises(ConnectorServiceUnavailableError):
            list(rest.list_catalogs())
    finally:
        rest.close()


def test_paginated_listing_does_not_time_out_while_the_caller_scans_children(
    monkeypatch,
):
    # The catalog iterator stays suspended during potentially lengthy schema and file traversal.
    clock = [0.0]

    def respond(request):
        if request.url.params.get("page_token"):
            return httpx.Response(200, json={"catalogs": [{"name": "later"}]})
        return httpx.Response(
            200,
            json={"catalogs": [{"name": "first"}], "next_page_token": "second"},
        )

    rest = make_client(respond)
    monkeypatch.setattr(
        "app.unity_catalog.connector.client.monotonic", lambda: clock[0]
    )
    listing = rest.list_catalogs()
    assert next(listing)["name"] == "first"
    clock[0] += 360.0
    assert list(listing) == [{"name": "later"}]
    rest.close()


def test_tag_pages_preserve_exact_keys_and_empty_or_absent_values():
    # A provider may emit an empty page before returning assignments.
    fixtures = {
        None: {"next_page_token": "next"},
        "next": {
            "tag_assignments": [
                {
                    "entity_type": "catalogs",
                    "entity_name": "demo",
                    "tag_key": "Business Owner",
                    "tag_value": "inherited",
                    "inherited": True,
                },
                {
                    "entity_type": "columns",
                    "entity_name": "demo.sales.orders.email",
                    "tag_key": "Business Owner",
                    "tag_value": "",
                },
                {
                    "entity_type": "columns",
                    "entity_name": "demo.sales.orders.email",
                    "tag_key": "business owner",
                },
            ]
        },
    }

    def handler(request):
        assert request.url.path.endswith("/columns/demo.sales.orders.email/tags")
        return httpx.Response(200, json=fixtures[request.url.params.get("page_token")])

    rest = make_client(handler)
    try:
        assert rest.read_entity_tags("columns", "demo.sales.orders.email") == {
            "Business Owner": "",
            "business owner": None,
        }
    finally:
        rest.close()


@pytest.mark.parametrize(
    "failed_response, error",
    [
        (httpx.Response(403), ConnectorPermissionError),
        (httpx.Response(200, json={"incomplete": True}), ConnectorDiscoveryError),
        (httpx.Response(200, json={"tag_assignments": None}), ConnectorDiscoveryError),
        (
            httpx.Response(200, json={"next_page_token": "next"}),
            ConnectorDiscoveryError,
        ),
    ],
)
def test_tag_failed_continuation_does_not_return_a_partial_snapshot(
    failed_response, error
):
    # A permission error, malformed row collection or repeated cursor is never emptiness.
    def handler(request):
        if request.url.params.get("page_token"):
            return failed_response
        return httpx.Response(
            200,
            json={
                "next_page_token": "next",
                "tag_assignments": [
                    {
                        "entity_type": "volumes",
                        "entity_name": "demo.docs.okf",
                        "tag_key": "knowledge_format",
                        "tag_value": "okf",
                    }
                ],
            },
        )

    rest = make_client(handler)
    try:
        with pytest.raises(error):
            rest.read_entity_tags("volumes", "demo.docs.okf")
    finally:
        rest.close()

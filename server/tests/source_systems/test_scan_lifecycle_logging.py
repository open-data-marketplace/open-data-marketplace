"""Verify that operational scan diagnostics remain bounded and safe."""

import logging

from app.source_systems import scan_logging
from tests.core.test_structured_logging import _run_script


def test_progress_and_batch_logs_sample_committed_assets(monkeypatch, caplog):
    # A busy worker emits one aggregate and one debug sample per elapsed window.
    current = 0.0
    monkeypatch.setattr(scan_logging, "monotonic", lambda: current)
    progress = scan_logging.ScanProgressLog()
    counts = {"assets_created": 1, "assets_updated": 1, "assets_unchanged": 2}
    with caplog.at_level(logging.DEBUG, logger=scan_logging.__name__):
        for _ in range(1000):
            progress.batch(counts, current)
        current = 31
        progress.batch(counts, 30)
        for _ in range(1000):
            progress.batch(counts, current)
    batches = [r for r in caplog.records if r.msg == "scan.batch_completed"]
    aggregates = [r for r in caplog.records if r.msg == "scan.progress"]
    assert len(batches) == 2
    assert len(aggregates) == 1
    assert aggregates[0].scan_fields["assets_committed"] == 4004


def test_rendered_scan_events_use_the_safe_projection():
    # Confirm actual stdout carries only approved labels, counters and safe exception frames.
    result = _run_script(
        """
from app.core.logging import configure_logging
from app.source_systems.scan_logging import emit_scan, scan_log_context
configure_logging()
with scan_log_context(10, 5, 'a' * 32, 'scanner'):
    try:
        raise RuntimeError('private-provider-url')
    except RuntimeError as error:
        emit_scan('scan.failed', 40, status='failed', reason_code='sync_failed',
                  error=error, error_type='RuntimeError', raw_provider='private-metadata')
""",
        environment="PRODUCTION",
    )
    import json

    row = json.loads(result.stdout)
    assert row["event"] == "scan.failed"
    assert row["scan_job_id"] == 10 and row["source_system_id"] == 5
    assert row["error_type"] == "RuntimeError"
    assert row["exception_chain"][0]["frames"]
    assert "private-" not in result.stdout + result.stderr


def test_operational_handler_failure_is_isolated(monkeypatch):
    # A handler failure after commit cannot change the scanner or HTTP result.
    def failed(*_args, **_kwargs):
        raise RuntimeError("unavailable log sink")

    monkeypatch.setattr(scan_logging.logger, "log", failed)
    monkeypatch.setattr(scan_logging.logger, "isEnabledFor", lambda _: True)
    scan_logging.emit_scan("scan.completed", status="succeeded")


def test_rendered_quality_mapping_warnings_retain_only_bounded_identifiers():
    # The production structlog projection must retain mapping context without leaking evidence payloads.
    result = _run_script(
        """
from app.core.logging import configure_logging
from app.source_systems.scan_logging import emit_scan, scan_log_context
configure_logging()
with scan_log_context(10, 5, 'a' * 32, 'scanner'):
    emit_scan('scan.quality_mapping_unresolved', 30,
              phase='quality_mapping', provider='soda',
              reason_code='asset_not_uniquely_mapped', target_source_system_id=12,
              external_check_id='check-1', datasource_id='source-1', dataset_id='dataset-1',
              catalog_name='bank', database_name='risk', table_name='positions',
              column_name='Amount/€', table_match_count=1, subject_match_count=0,
              expected_qualified_name='unity_catalog://source/bank/risk/positions/Amount%2F%E2%82%AC',
              result={'password': 'private-result'}, definition='private-definition')
    emit_scan('scan.quality_mapping_unresolved', 30, reason_code='unsupported_scope',
              column_name={'password': 'private-object'}, table_name='private\\ninjection',
              datasource_id='x' * 256, expected_qualified_name='x' * 2049)
    emit_scan('scan.failed', 40, catalog_name='private-unapproved-catalog')
""",
        environment="PRODUCTION",
    )
    import json

    warning, invalid, other_event = map(json.loads, result.stdout.splitlines())
    assert warning["level"] == "warning"
    assert warning["scan_job_id"] == 10 and warning["source_system_id"] == 5
    assert warning["target_source_system_id"] == 12
    assert warning["catalog_name"] == "bank"
    assert warning["database_name"] == "risk"
    assert warning["table_name"] == "positions"
    assert warning["column_name"] == "Amount/€"
    assert warning["subject_match_count"] == 0
    assert warning["expected_qualified_name"].endswith("Amount%2F%E2%82%AC")
    assert "column_name" not in invalid and "table_name" not in invalid
    assert "datasource_id" not in invalid and "expected_qualified_name" not in invalid
    assert "catalog_name" not in other_event
    assert "private" not in result.stdout + result.stderr

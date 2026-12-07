"""Display activity is bounded and has no permission to change scan semantics."""

from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.progress import ACTIVITY_LIMIT, ScanActivityLog, record_activity


def test_activity_is_bounded_monotonic_and_does_not_relabel_discovery():
    # Progress is an observation journal, not an alternative source of mutation counts.
    run = SourceSystemSyncRun(
        source_system_id=1, trigger_type="manual", assets_created=0
    )
    for number in range(ACTIVITY_LIMIT + 20):
        record_activity(run, "reading", f"Received metadata batch {number}.")
    log = ScanActivityLog.model_validate(run.progress_json)
    assert len(log.activities) == ACTIVITY_LIMIT
    assert log.sequence == ACTIVITY_LIMIT + 20
    assert log.activities[0].sequence == 21
    assert len({entry.sequence for entry in log.activities}) == ACTIVITY_LIMIT
    assert run.assets_created == 0
    assert log.activities[-1].at.tzinfo is not None

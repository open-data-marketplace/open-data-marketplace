"""A bounded, configuration-free operational summary for Source system readers."""

from datetime import timedelta

from sqlalchemy import BigInteger, cast, func, select
from sqlalchemy.orm import Session

from app.assets.service import _utcnow
from app.data_quality.model import DataQualityCheck
from app.source_systems.model import SourceQualityMetrics, SourceSystemSyncRun
from app.source_systems.schemas import SourceOverviewScan, SourceSystemOverviewRead
from app.source_systems.service import get_source_system


def read_overview(
    system_id: int, days: int, db: Session, *, catalogue_only: bool = False
) -> SourceSystemOverviewRead:
    # Match signed-in catalogue visibility; never load credentials or pinned scope snapshots.
    system = get_source_system(system_id, db)
    quality = system.source_type == "soda"
    now = _utcnow()
    start = now - timedelta(days=days)
    run = SourceSystemSyncRun
    source = (
        run.source_system_id == system_id,
        run.job_kind == ("quality" if quality else "sync"),
    )
    finished = (run.status.notin_(("queued", "running")), run.completed_at.is_not(None))
    period = (*source, *finished, run.completed_at >= start, run.completed_at <= now)
    # Sum committed quality counters over the full period, not just chart samples.
    metric_keys = list(SourceQualityMetrics.__annotations__) if quality else []
    totals = db.execute(
        select(
            func.count(),
            func.count().filter(run.status == "succeeded"),
            func.count().filter(run.status == "partially_succeeded"),
            func.coalesce(func.sum(run.assets_created), 0),
            *[
                func.sum(cast(run.quality_metrics_json[key].as_string(), BigInteger))
                for key in metric_keys
            ],
        ).where(*period)
    ).one()
    quality_metrics = (
        {
            key: int(totals[index + 4])
            for index, key in enumerate(metric_keys)
            if totals[index + 4] is not None
        }
        if quality
        else None
    )
    # Retained definitions belong to this provider instance, not the physical source it enriches.
    quality_check_count = (
        db.scalar(
            select(func.count())
            .select_from(DataQualityCheck)
            .where(
                DataQualityCheck.provider == system.source_type,
                DataQualityCheck.external_instance == f"source-system:{system_id}",
            )
        )
        if quality
        else None
    )

    # Select only public outcome columns and cap detail rows independently of period totals.
    columns = [getattr(run, name) for name in SourceOverviewScan.model_fields]
    ordered = select(*columns).order_by(run.completed_at.desc(), run.id.desc())
    chart = db.execute(ordered.where(*period).limit(10)).mappings().all()
    recent = (
        db.execute(
            select(*columns)
            .where(*source, *(finished if catalogue_only else ()))
            .order_by(run.created_at.desc(), run.id.desc())
            .limit(3)
        )
        .mappings()
        .all()
    )
    latest = db.execute(ordered.where(*source, *finished).limit(1)).mappings().first()
    success = (
        db.execute(
            ordered.where(*source, *finished, run.status == "succeeded").limit(1)
        )
        .mappings()
        .first()
    )
    return SourceSystemOverviewRead(
        days=days,
        period_started_at=start,
        as_of=now,
        scans_total=totals[0],
        scans_succeeded=totals[1],
        scans_partial=totals[2],
        assets_created=totals[3],
        quality_check_count=quality_check_count,
        quality_metrics_json=quality_metrics,
        chart_scans=[SourceOverviewScan.model_validate(row) for row in reversed(chart)],
        recent_scans=[SourceOverviewScan.model_validate(row) for row in recent],
        latest_completed_scan=SourceOverviewScan.model_validate(latest)
        if latest
        else None,
        last_successful_scan=SourceOverviewScan.model_validate(success)
        if success
        else None,
    )

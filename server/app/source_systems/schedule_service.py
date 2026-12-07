"""UTC occurrence calculations with explicit local-wall-time cron/DST policy."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from croniter import CroniterBadCronError, CroniterBadDateError, croniter


def validate_cron(expression: str) -> str:
    if len(expression.split()) != 5 or not croniter.is_valid(expression):
        raise ValueError("Cron must be a valid five-field expression")
    try:
        croniter(
            expression, datetime(2000, 1, 1, tzinfo=UTC), max_years_between_matches=8
        ).get_next(datetime)
    except (CroniterBadCronError, CroniterBadDateError, ValueError):
        raise ValueError(
            "Cron has no supported occurrence within eight years"
        ) from None
    return expression


def next_occurrence(
    *,
    after: datetime,
    interval_minutes: int | None,
    cron_expression: str | None,
    timezone: str,
) -> datetime:
    """Return naive UTC, strictly after `after`; skip gaps and use fold=0 once."""
    zone = ZoneInfo(timezone)
    instant = (
        after.replace(tzinfo=UTC) if after.tzinfo is None else after.astimezone(UTC)
    )
    if interval_minutes is not None:
        return (instant + timedelta(minutes=interval_minutes)).replace(tzinfo=None)
    if cron_expression is None:
        raise ValueError("An enabled schedule requires an expression")
    validate_cron(cron_expression)
    iterator = croniter(
        cron_expression,
        instant.astimezone(zone).replace(tzinfo=None),
        max_years_between_matches=8,
    )
    # A timezone gap can skip at most a day of minute occurrences. Keep malformed
    # or exotic rules bounded rather than spinning in the scheduler transaction.
    for _ in range(4096):
        local = iterator.get_next(datetime)
        candidate = local.replace(tzinfo=zone, fold=0).astimezone(UTC)
        if (
            candidate.astimezone(zone).replace(tzinfo=None) == local
            and candidate > instant
        ):
            return candidate.replace(tzinfo=None)
    raise ValueError("No valid cron occurrence was found")

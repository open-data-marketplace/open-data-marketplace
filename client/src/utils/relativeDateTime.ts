const relativeTimeFormatter = new Intl.RelativeTimeFormat(undefined, { numeric: 'always' })

export function parseUtcTimestamp(value: string) {
  // An API instant without a supplied offset represents UTC, unlike a calendar day.
  const timestamp = /(?:z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`
  return new Date(timestamp)
}

export function formatRelativeDateTime(value: string | null | undefined, now = Date.now()) {
  if (!value) return 'Never'

  const timestamp = parseUtcTimestamp(value)
  if (Number.isNaN(timestamp.getTime())) return 'Unknown'

  const differenceSeconds = (timestamp.getTime() - now) / 1000
  const elapsedSeconds = Math.abs(differenceSeconds)
  if (elapsedSeconds < 60) return 'Just now'

  const unit =
    elapsedSeconds < 3600
      ? { name: 'minute' as const, seconds: 60 }
      : elapsedSeconds < 86400
        ? { name: 'hour' as const, seconds: 3600 }
        : { name: 'day' as const, seconds: 86400 }
  return relativeTimeFormatter.format(Math.round(differenceSeconds / unit.seconds), unit.name)
}

export function formatExactDateTime(value: string | null | undefined) {
  if (!value) return 'Never'

  const timestamp = parseUtcTimestamp(value)
  if (Number.isNaN(timestamp.getTime())) return 'Unknown date'

  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(timestamp)
}

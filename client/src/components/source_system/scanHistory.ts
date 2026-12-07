import type { SourceSystemSyncRunRead } from '../../services/generated/source_system_sync_run_read'

import type { PublicSourceScanRead } from '../../services/generated/public_source_scan_read'

type Run = SourceSystemSyncRunRead
export type ScanSummary = Run | PublicSourceScanRead
export const scanStatuses: Run['status'][] = [
  'queued',
  'running',
  'succeeded',
  'partially_succeeded',
  'failed',
  'cancelled',
]
// History labels follow public execution states, including partial outcomes.
export function scanStatus(status: Run['status']) {
  return {
    queued: 'Queued',
    running: 'Running',
    succeeded: 'Succeeded',
    partially_succeeded: 'Partially succeeded',
    failed: 'Failed',
    cancelled: 'Cancelled',
  }[status]
}
export function scanTone(status: Run['status']) {
  // Outcome colors never imply a successful connection test.
  return status === 'succeeded'
    ? 'success'
    : status === 'failed'
      ? 'danger'
      : status === 'partially_succeeded'
        ? 'warning'
        : ['running', 'queued'].includes(status)
          ? 'info'
          : 'neutral'
}
export function scanDate(value: string | null) {
  // Naive API timestamps are UTC; display in the user's local timezone.
  return value
    ? new Date(`${value}${/Z|[+-]\d\d:\d\d$/.test(value) ? '' : 'Z'}`).toLocaleString('en-GB', {
        dateStyle: 'medium',
        timeStyle: 'short',
      })
    : '—'
}
export function scanDuration(run: ScanSummary) {
  // Running/queued executions have no final duration; do not present elapsed time as completion.
  if (!run.started_at || !run.completed_at) return run.status === 'running' ? 'In progress' : '—'
  const utc = (value: string) => Date.parse(`${value}${/Z|[+-]\d\d:\d\d$/.test(value) ? '' : 'Z'}`)
  const seconds = Math.max(0, Math.round((utc(run.completed_at) - utc(run.started_at)) / 1000))
  if (seconds >= 3600) return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`
  return seconds >= 60
    ? `${Math.floor(seconds / 60)}m${seconds % 60 ? ` ${seconds % 60}s` : ''}`
    : `${seconds}s`
}
export function scanChanges(run: ScanSummary, quality = false) {
  // Change counters describe committed work, even when an execution later fails.
  if (quality || ('job_kind' in run && run.job_kind === 'quality')) {
    const metrics = run.quality_metrics_json
    return `${metrics?.checks_created ?? 0} checks created · ${metrics?.results_created ?? 0} results saved`
  }
  const count = run.assets_created + run.assets_updated + run.assets_marked_missing
  if (count) return `${count.toLocaleString()} asset changes`
  if ('trigger_type' in run) {
    if (run.attributes_updated)
      return `${run.attributes_updated.toLocaleString()} attribute changes`
    if (run.relationships_created)
      return `${run.relationships_created.toLocaleString()} relationship changes`
    if (run.domain_changes) return `${run.domain_changes.toLocaleString()} assignment changes`
  }
  return run.status === 'succeeded' ? 'No changes' : 'No changes recorded'
}
export function scanTrigger(run: Pick<Run, 'trigger_type'>) {
  // The public contract calls application/API submissions “api”; retain that distinction in the label.
  return { manual: 'Manual', scheduled: 'Scheduled', api: 'Application / API' }[run.trigger_type]
}
export function scanMatches(run: ScanSummary, query: string) {
  // Search all supported execution identifiers and readable date/status/trigger fields.
  return [
    run.id,
    scanDate(run.started_at || run.created_at),
    run.started_at,
    run.created_at,
    scanStatus(run.status),
    run.status,
    ...('trigger_type' in run ? [scanTrigger(run), run.error_code] : []),
  ]
    .join(' ')
    .toLocaleLowerCase()
    .includes(query.trim().toLocaleLowerCase())
}

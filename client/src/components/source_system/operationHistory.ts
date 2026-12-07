import type { ScanHistoryRead as Operation } from '../../services/generated/scan_history_read'

export function operationName(kind: Operation['operation'], connector?: string): string {
  // Catalog listing remains visibly separate from metadata import and quality collection.
  if (kind === 'lineage_extraction') return 'Lineage extraction'
  if (connector === 'databricks_sql_warehouse') return 'SQL enrichment'
  return {
    metadata_scan: 'Metadata scan',
    catalog_listing: 'Catalog listing',
    quality_scan: 'Quality scan',
    lineage_extraction: 'Lineage extraction',
  }[kind]
}
export function operationTimestamp(value: string | null): string {
  // Operational timing includes seconds while preserving the reader's local timezone.
  if (!value) return '—'
  const normalized = `${value}${/Z|[+-]\d\d:\d\d$/.test(value) ? '' : 'Z'}`
  return new Date(normalized).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'medium' })
}
export function operationNumber(value: number | null | undefined): string {
  // Unknown historical measurements must not be presented as measured zeros.
  return value == null ? '—' : value.toLocaleString('en-GB')
}
export function operationSeconds(value: number | null | undefined): string {
  // The API supplies durations directly; display units without recomputing completion from browser time.
  if (value == null) return '—'
  if (value > 0 && value < 1) return '<1s'
  const seconds = Math.max(0, Math.round(value))
  if (seconds >= 3600) return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`
  return seconds >= 60 ? `${Math.floor(seconds / 60)}m ${seconds % 60}s` : `${seconds}s`
}
export function operationDuration(operation: Operation): string {
  // Live elapsed time is not a completed execution duration.
  return operation.status === 'running'
    ? 'In progress'
    : operationSeconds(operation.execution_seconds)
}
export function operationRequester(operation: Operation): string {
  // Resolve friendly identities when available and remain explicit about deleted or uncaptured callers.
  return (
    operation.requester_label ||
    (operation.requested_by_id != null
      ? `User #${operation.requested_by_id}`
      : operation.origin === 'scheduled'
        ? 'Configured schedule'
        : 'Not recorded')
  )
}
export function operationOrigin(origin: string): string {
  // Stable origin codes retain their established manual, application and scheduled meanings.
  return { manual: 'Manual', api: 'API', scheduled: 'Scheduled' }[origin] || origin
}
export function diagnosticTitle(code: string): string {
  // Readable headings complement the backend's authoritative explanation and recovery action.
  return (
    (
      {
        invalid_configuration: 'Invalid scan configuration',
        permission_denied: 'Metadata access denied',
        authentication_failed: 'Authentication failed',
        request_timeout: 'Source request timed out',
        connection_unavailable: 'Source could not be reached',
        credentials_unavailable: 'Saved credentials unavailable',
        rate_limited: 'Source request limit reached',
        service_unavailable: 'Source service unavailable',
        incomplete_discovery: 'Discovery was not confirmed complete',
        setup_changed: 'Source settings changed',
        unknown_failure: 'Cause not recorded',
      } as Record<string, string>
    )[code] || code.replace(/_/g, ' ')
  )
}
export function diagnosticStage(stage: string): string {
  // Stage labels identify the failed activity without disclosing object names.
  return (
    (
      {
        connection: 'Connection',
        list_catalogs: 'List catalogs',
        read_metadata: 'Read metadata',
        finalization: 'Finalization',
        execution: 'Execution',
      } as Record<string, string>
    )[stage] || stage
  )
}

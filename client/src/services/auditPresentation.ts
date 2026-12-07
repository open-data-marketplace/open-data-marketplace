import type { AuditExplorerEntry } from './generated/audit_explorer_entry'

export const actorLabels = {
  user: 'Users',
  agent: 'External agents',
  application: 'External applications',
  assistant: 'Internal assistants',
  system: 'System operations',
  anonymous: 'Unauthenticated',
}
export const operationLabels = {
  create: 'Created',
  update: 'Updated',
  delete: 'Deleted',
  import: 'Imported',
  publish: 'Published',
  approve: 'Approved',
  reject: 'Rejected',
  assign: 'Assigned',
  unassign: 'Unassigned',
  enable: 'Enabled',
  disable: 'Disabled',
  revoke: 'Revoked',
  restore: 'Restored',
  authenticate: 'Authentication',
  authorize: 'Authorization',
}
export const sourceLabels = {
  api: 'API',
  mcp: 'MCP',
  assistant: 'ASSISTANT',
  worker: 'WORKER',
  system: 'SYSTEM',
  import: 'IMPORT',
}
export const outcomeLabels = { success: 'Succeeded', failure: 'Failed', denied: 'Denied' }
export function readable(value: string) {
  // Canonical field names are readable without implying extra business meaning.
  return value.replace(/_/g, ' ').replace(/^./, (first) => first.toUpperCase())
}
export function timestamp(value: string) {
  // The API always sends UTC instants; administrators read their local timezone.
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(value),
  )
}
export function changeLabel(event: AuditExplorerEntry) {
  // Retained descriptions carry the original intent; legacy descriptions remain verbatim.
  return event.description || operationLabels[event.operation]
}
export function object(value: unknown): Record<string, unknown> | null {
  // Audited JSON is untrusted structured data, never markup or executable expressions.
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}
export function stateText(value: unknown): string {
  // Missing, NULL, redacted and uncaptured evidence must remain visibly distinct.
  const state = object(value)
  if (!state) return 'Not captured'
  if (state.value_policy === 'redacted') return 'Redacted'
  if (state.present === false)
    return (
      (
        {
          missing: 'Not present',
          not_captured: 'Not captured',
          omitted_too_large: 'Not retained (too large)',
        } as Record<string, string>
      )[String(state.reason)] ?? 'Not captured'
    )
  if (state.type === 'revision')
    return `${readable(String(state.revision_type))} #${state.revision_id}${state.content_hash ? ` · ${state.content_hash}` : ''}`
  if (state.present !== true) return 'Not captured'
  if (state.value === null) return 'NULL'
  return typeof state.value === 'object'
    ? JSON.stringify(state.value, null, 2)
    : String(state.value)
}

export function subjectTitle(value: NonNullable<AuditExplorerEntry['subject_type']>) {
  // Canonical subject headings use the established business capitalization.
  const labels = {
    user: 'User',
    data_domain: 'Data Domain',
    application_domain: 'Application Domain',
    data_product: 'Data Product',
    use_case: 'Use Case',
    data_use_contract: 'Data Use Contract',
    business_term: 'Business Term',
    glossary: 'Glossary',
    data_asset: 'Data Asset',
    critical_data_element: 'Critical Data Element',
    data_issue: 'Data Issue',
    data_quality: 'Data Quality',
    classification: 'Classification',
    tag: 'Tag',
  }
  return labels[value]
}

export function subjectHeading(event: AuditExplorerEntry) {
  // Subjectless security events are intentional, whereas legacy receipts may lack classification.
  return event.subject_type
    ? subjectTitle(event.subject_type)
    : event.event_category === 'security'
      ? 'Security event'
      : 'Legacy record'
}
export function subjectDisplay(event: AuditExplorerEntry) {
  // Lack of a captured name never proves deletion; security reasons are not entity identities.
  if (event.subject_label) return event.subject_label
  if (event.event_category === 'security' && !event.subject_type) return readable(event.object_id)
  return `${event.subject_type ? '#' + event.subject_id : event.object_type + ' #' + event.object_id} (name unavailable)`
}

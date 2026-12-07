// History labels describe the recorded operation, independently of today's issue state.
const titles: Record<string, string> = {
  CREATED: 'Issue reported',
  AUTOMATED_REPORT: 'Issue reported by Data Quality monitoring',
  QUALITY_OBSERVATION: 'Data Quality observation recorded',
  PASSING_OBSERVATION: 'Passing check result recorded',
  TRIAGE_STARTED: 'Initial review started',
  TRIAGED: 'Issue triaged',
  TRIAGE_COMPLETED: 'Triage completed',
  ASSIGNED: 'Accountable owner changed',
  EDITED: 'Issue details updated',
  PLANNING_EDITED: 'Planning updated',
  PLANNED: 'Remediation planned',
  PLANNING_COMPLETED: 'Remediation planned',
  IN_PROGRESS: 'Remediation started',
  SUBMITTED_FOR_VERIFICATION: 'Submitted for verification',
  VERIFICATION_REJECTED: 'Returned for remediation',
  VERIFIED_AND_CLOSED: 'Verified and closed',
  CLOSED: 'Issue closed',
  RISK_ACCEPTED: 'Risk accepted',
  REOPENED: 'Issue reopened',
  ACTION_ADDED: 'Remediation action added',
  ACTION_CHANGED: 'Remediation action changed',
  EVIDENCE_ADDED: 'Evidence added',
  BLOCKED: 'Issue blocked',
  UNBLOCKED: 'Issue unblocked',
  DEMO_SEED_MANIFEST: 'Demo seed manifest',
  BASELINE: 'Baseline recorded',
}
export function historyEventTitle(type: string): string {
  return titles[type] ?? historyStatus(type)
}
export function historyStatus(status: string): string {
  return status
    .replace(/_/g, ' ')
    .toLowerCase()
    .replace(/^./, (c) => c.toUpperCase())
}
export function historyDate(value: string): string {
  // Match the issue page's local date/time presentation without losing an unparseable historic value.
  // Stored snapshot timestamps are naive UTC; regular API responses already include an offset.
  const timestamp = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?$/.test(value)
    ? `${value}Z`
    : value
  const date = new Date(timestamp)
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(date)
}
export function historyVersion(number: number, status: string): string {
  return `Version ${number} · ${historyStatus(status)}`
}

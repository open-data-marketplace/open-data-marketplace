import { apiFetch, ApiError, request } from './auth'
import type { IssueCreate } from './generated/issue_create'
import type { IssueContextRequest } from './generated/issue_context_request'
import type { IssueContextDraft } from './generated/issue_context_draft'
import type { IssueDetail } from './generated/issue_detail'
import type { AssignmentCandidate } from './generated/assignment_candidate'
import type { IssuePage } from './generated/issue_page'
import type { IssueSummary } from './generated/issue_summary'
import type { IssueFilterOptions } from './generated/issue_filter_options'
import type { IssuePatch } from './generated/issue_patch'
import type { PlanningPatch } from './generated/planning_patch'
import type { ActionCreate } from './generated/action_create'
import type { ActionPatch } from './generated/action_patch'
import type { ActionRead } from './generated/action_read'
import type { EvidenceCreate } from './generated/evidence_create'
import type { EvidenceRead } from './generated/evidence_read'
import type { EventPage } from './generated/event_page'
import type { ExternalLinkRead } from './generated/external_link_read'
import type { IssueRevisionRead } from './generated/issue_revision_read'
import type { IssueHistoryDetails } from './generated/issue_history_details'
import type { LifecycleStageDetails } from './generated/lifecycle_stage_details'
import type { CompleteTriageCommand } from './generated/complete_triage_command'
import type { CompletePlanningCommand } from './generated/complete_planning_command'
import type { ReasonCommand } from './generated/reason_command'
import type { CompleteVerificationCommand } from './generated/complete_verification_command'
import type { RemediationSuggestionsDraft } from './generated/remediation_suggestions_draft'
import type { Versioned } from './generated/versioned'

export type { IssueCreate, IssueDetail, AssignmentCandidate }

// Prepare an editable intake draft without creating an issue.
export const validateIssueContext = (data: IssueContextRequest, signal?: AbortSignal) =>
  request<IssueContextDraft>('/data-issues/validate-context', 'POST', data, undefined, signal)

export type IssueSort = 'due_date' | 'newest' | 'updated' | 'severity'
export interface IssueQuery {
  scope?: 'open' | 'closed'
  owned_by_me?: boolean
  reported_by_me?: boolean
  reporter_id?: number
  unassigned?: boolean
  overdue?: boolean
  awaiting_verification?: boolean
  data_domain_ids?: number[]
  categories?: string[]
  unclassified?: boolean
  severities?: string[]
  statuses?: string[]
  owner_id?: number
  closure_outcome?: string
  created_from?: string
  created_to?: string
  target_from?: string
  target_to?: string
  updated_from?: string
  updated_to?: string
  search?: string
  sort?: IssueSort
  offset?: number
  limit?: number
  signal?: AbortSignal
}

function issueParams(query: IssueQuery): URLSearchParams {
  // Repeated keys carry multi-select values to the shared server filter specification.
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (key === 'signal' || value === undefined || value === '' || value === false) continue
    if (Array.isArray(value)) value.forEach((item) => params.append(key, String(item)))
    else params.set(key, String(value))
  }
  return params
}

export const getIssues = (query: IssueQuery) =>
  request<IssuePage>(
    `/data-issues?${issueParams(query)}`,
    'GET',
    undefined,
    undefined,
    query.signal,
  )
export const getIssueSummary = (query: IssueQuery) =>
  request<IssueSummary>(
    `/data-issues/summary?${issueParams(query)}`,
    'GET',
    undefined,
    undefined,
    query.signal,
  )
export const getIssueFilterOptions = () =>
  request<IssueFilterOptions>('/data-issues/filter-options', 'GET')
// Finder reads can be cancelled when the user changes the search or leaves the dialog.
export const getIssue = (id: number, signal?: AbortSignal) =>
  request<IssueDetail>(`/data-issues/${id}`, 'GET', undefined, undefined, signal)
// Revision reads expose the state after each recorded issue change.
export const getIssueRevisions = (id: number) =>
  request<IssueRevisionRead[]>(`/data-issues/${id}/revisions`, 'GET')
export const getIssueHistoryDetails = (id: number, kind: 'event' | 'revision', entryId: number) =>
  request<IssueHistoryDetails>(
    `/data-issues/${id}/${kind === 'event' ? 'events' : 'revisions'}/${entryId}`,
    'GET',
  )
// Stage resolution uses the same immutable revisions as the History tab.
export const getIssueLifecycleStage = (id: number, stage: LifecycleStageDetails['stage']) =>
  request<LifecycleStageDetails>(`/data-issues/${id}/lifecycle/${stage}`, 'GET')

export type IssueCommand =
  | 'triage'
  | 'start-triage'
  | 'assign'
  | 'plan'
  | 'start'
  | 'block'
  | 'unblock'
  | 'submit-for-verification'
  | 'reject-verification'
  | 'verify-and-close'
  | 'close'
  | 'accept-risk'
  | 'reopen'

export const patchIssue = (id: number, data: IssuePatch) =>
  request<IssueDetail>(`/data-issues/${id}`, 'PATCH', data)
export const patchIssuePlanning = (id: number, data: PlanningPatch) =>
  request<IssueDetail>(`/data-issues/${id}/planning`, 'PATCH', data)
// Calendar-only targets follow the same local-noon convention in every issue form.
export const issueTargetDate = (value: string): string | null =>
  value ? new Date(`${value}T12:00:00`).toISOString() : null
export const completeIssuePlanning = (id: number, data: CompletePlanningCommand) =>
  request<IssueDetail>(`/data-issues/${id}/complete-planning`, 'POST', data)
// The server sends controlled classifications, eligible IDs/roles and today; narratives remain local.
export const suggestIssueActions = (id: number, data: Versioned, signal?: AbortSignal) =>
  request<RemediationSuggestionsDraft>(
    `/data-issues/${id}/suggest-actions`,
    'POST',
    data,
    undefined,
    signal,
  )
export async function completeIssueTriage(
  id: number,
  data: CompleteTriageCommand,
  files: File[],
): Promise<IssueDetail> {
  return completeIssueReview(id, 'complete-triage', data, files)
}
export async function completeIssueVerification(
  id: number,
  data: CompleteVerificationCommand,
  files: File[],
): Promise<IssueDetail> {
  return completeIssueReview(id, 'complete-verification', data, files)
}
async function completeIssueReview(
  id: number,
  command: 'complete-triage' | 'complete-verification',
  data: CompleteTriageCommand | CompleteVerificationCommand,
  files: File[],
): Promise<IssueDetail> {
  // One multipart command saves the reviewed values, retained evidence and issue revision.
  const body = new FormData()
  body.append('data', JSON.stringify(data))
  for (const file of files) body.append('files', file, file.name)
  const response = await apiFetch(`/data-issues/${id}/${command}`, { method: 'POST', body })
  if (!response.ok) {
    const error: { detail?: unknown } | null = await response.json().catch(() => null)
    throw new ApiError(
      typeof error?.detail === 'string'
        ? error.detail
        : `${command === 'complete-triage' ? 'Triage' : 'Verification'} could not be completed. Review the fields and try again. Your entries are kept.`,
      response.status,
    )
  }
  return response.json()
}

export async function getIssueEvidenceFile(id: number, evidenceId: number): Promise<Blob> {
  // Previews and downloads use the same authenticated issue visibility checks.
  const response = await apiFetch(`/data-issues/${id}/evidence/${evidenceId}/file`, {
    method: 'GET',
  })
  if (response.status === 422)
    throw new ApiError(
      'This spreadsheet cannot be downloaded. Ask the uploader for a formula-free CSV or values-only XLSX.',
      response.status,
    )
  if (!response.ok) throw new ApiError('Could not load this evidence file.', response.status)
  return response.blob()
}

export async function downloadIssueEvidence(id: number, evidence: EvidenceRead): Promise<void> {
  // Files remain private even when a user chooses to save a copy locally.
  const file = await getIssueEvidenceFile(id, evidence.id)
  const url = URL.createObjectURL(file)
  const link = document.createElement('a')
  link.href = url
  link.download = evidence.attachment_filename ?? 'evidence'
  link.click()
  URL.revokeObjectURL(url)
}
export const runIssueCommand = (id: number, command: IssueCommand, data: object) =>
  request<IssueDetail>(`/data-issues/${id}/${command}`, 'POST', data)
export const startIssueRemediation = (id: number, data: ReasonCommand) =>
  runIssueCommand(id, 'start', data)
export const getIssueActions = (id: number) =>
  request<ActionRead[]>(`/data-issues/${id}/actions`, 'GET')
export const createIssueAction = (id: number, data: ActionCreate) =>
  request<ActionRead>(`/data-issues/${id}/actions`, 'POST', data)
export const patchIssueAction = (id: number, actionId: number, data: ActionPatch) =>
  request<ActionRead>(`/data-issues/${id}/actions/${actionId}`, 'PATCH', data)
export const getIssueEvidence = (id: number) =>
  request<EvidenceRead[]>(`/data-issues/${id}/evidence`, 'GET')
export const getIssueExternalLinks = (id: number) =>
  request<ExternalLinkRead[]>(`/data-issues/${id}/external-links`, 'GET')
export const createIssueEvidence = (id: number, data: EvidenceCreate) =>
  request<EvidenceRead>(`/data-issues/${id}/evidence`, 'POST', data)
export const getIssueEvents = (id: number, cursor?: number) =>
  request<EventPage>(
    `/data-issues/${id}/events?limit=25${cursor ? `&cursor=${cursor}` : ''}`,
    'GET',
  )
export const getIssueAssignmentCandidates = (
  domainId: number,
  search: string,
  signal?: AbortSignal,
) =>
  request<AssignmentCandidate[]>(
    `/data-issues/assignment-candidates?${new URLSearchParams({ data_domain_id: String(domainId), search, limit: '20' })}`,
    'GET',
    undefined,
    undefined,
    signal,
  )

export async function downloadIssues(query: IssueQuery): Promise<void> {
  // The server exports the complete authorized filter result and escapes spreadsheet formulas.
  const response = await apiFetch(`/data-issues/export?${issueParams(query)}`, { method: 'GET' })
  if (!response.ok) throw new ApiError('Could not export these issues.', response.status)
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = 'data-issues.csv'
  link.click()
  URL.revokeObjectURL(url)
}

export class IssueReportError extends ApiError {
  // Intake can associate server field validation with the user's retained draft.
  constructor(
    message: string,
    status: number,
    readonly fields: Record<string, string> = {},
  ) {
    super(message, status)
  }
}

export function searchIssueCandidates(productId: number, search: string, signal?: AbortSignal) {
  // The server resolves product ownership and its exact Data Domain; Assets imply no application context.
  const params = new URLSearchParams({ data_product_id: String(productId), search, limit: '20' })
  return request<AssignmentCandidate[]>(
    `/data-issues/assignment-candidates?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export async function reportIssue(data: IssueCreate): Promise<IssueDetail> {
  // Creates are never retried automatically because an interrupted response can follow a committed write.
  const response = await apiFetch('/data-issues', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
  if (!response.ok) {
    const body: { detail?: unknown } | null = await response.json().catch(() => null)
    const fields: Record<string, string> = {}
    if (Array.isArray(body?.detail)) {
      for (const item of body.detail) {
        if (
          item &&
          Array.isArray(item.loc) &&
          typeof item.loc[1] === 'string' &&
          typeof item.msg === 'string'
        )
          fields[item.loc[1]] = item.msg
      }
    }
    const message =
      response.status === 401
        ? 'Sign in again to report this issue. Your entries are kept.'
        : response.status === 403
          ? 'You no longer have permission to report this issue. Your entries are kept.'
          : typeof body?.detail === 'string'
            ? body.detail
            : 'The issue could not be reported. Review the fields and try again.'
    throw new IssueReportError(message, response.status, fields)
  }
  return response.json() as Promise<IssueDetail>
}

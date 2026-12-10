import { ApiError, request } from './auth'
import type { RevisionResponse } from './generated/revision_response'
import type { ApprovalScope } from './generated/approval_scope'
import type { MaskingPolicyOption } from './generated/masking_policy_option'
import type { AccessPolicyDocumentInput } from './generated/access_policy_document_input'
import type { ValidationResult } from './generated/validation_result'

export type { RevisionResponse, ApprovalScope, MaskingPolicyOption, AccessPolicyDocumentInput }

// Read complete immutable evidence for the owner review, retaining all other Product scopes.
export const currentRevision = (contract: number) =>
  request<RevisionResponse>(
    `/data-use-contracts/${contract}/revisions/current?include_document=true`,
    'GET',
  )
export const approvalScope = (contract: number, product: number) =>
  request<ApprovalScope>(
    `/data-use-contracts/${contract}/data-products/${product}/approval-scope`,
    'GET',
  )
export const maskingCatalog = (contract: number) =>
  request<MaskingPolicyOption[]>(
    `/data-use-contracts/${contract}/access-policies/masking-catalog`,
    'GET',
  )

// A commit is one complete, revision-checked Product addendum; retries retain their original key.
export const validatePolicies = (
  contract: number,
  revision: number,
  policies: AccessPolicyDocumentInput,
) =>
  request<ValidationResult>(`/data-use-contracts/${contract}/access-policies/validate`, 'POST', {
    expected_revision_id: revision,
    policies,
  })

// History and selection resolve immutable server revision identities for modal YAML comparison.
export const revisionHistory = (contract: number, offset = 0) =>
  request<import('./generated/revision_page').RevisionPage>(
    `/data-use-contracts/${contract}/revisions?offset=${offset}&limit=25`,
    'GET',
  )
export const readRevision = (contract: number, revision: number) =>
  request<RevisionResponse>(
    `/data-use-contracts/${contract}/revisions/${revision}?include_document=true`,
    'GET',
  )

// Requester amendments retain the exact approved revision until changed product owners approve.
export const amendBundles = (
  contract: number,
  data: import('./generated/bundle_amendment_request').BundleAmendmentRequest,
) =>
  request<RevisionResponse>(
    `/data-use-contracts/${contract}/revisions/bundle-amendments`,
    'POST',
    data,
  )

export function revisionError(cause: unknown, fallback: string): string {
  // Show server-provided field diagnostics, omitting rejected inputs and internal exception context.
  if (cause instanceof ApiError && Array.isArray(cause.detail)) {
    const messages = cause.detail.flatMap((issue: unknown) => {
      if (!issue || typeof issue !== 'object') return []
      const value = issue as Record<string, unknown>
      const message =
        typeof value.message === 'string'
          ? value.message
          : typeof value.msg === 'string'
            ? value.msg
            : null
      return message ? [`${typeof value.path === 'string' ? `${value.path}: ` : ''}${message}`] : []
    })
    if (messages.length) return messages.slice(0, 10).join(' · ')
  }
  return cause instanceof Error ? cause.message : fallback
}

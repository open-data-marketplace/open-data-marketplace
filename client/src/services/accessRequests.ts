import type { DataUseContractRequest } from './generated/data_use_contract_request'
import { request } from './auth'
import type { AccessRequestResult } from './generated/access_request_result'

export function getAccessRequest(id: number): Promise<AccessRequestResult> {
  // The server scopes saved usage intent to the authenticated requester.
  return request(`/data-use-contract-access-requests/${id}`, 'GET')
}

export function submitAccessRequest(review: AccessRequestResult): Promise<AccessRequestResult> {
  // Retries confirm the same immutable review instead of creating another contract.
  return request(`/data-use-contract-access-requests/${review.id}/submit`, 'POST', {
    request_key: review.request_key,
    confirmed: true,
  })
}

export function saveAccessRequest(
  information: DataUseContractRequest,
  saved?: AccessRequestResult,
) {
  // Draft edits rotate the confirmation key, preventing older pages from approving updated scope.
  const path = '/data-use-contract-access-requests'
  return request<AccessRequestResult>(
    saved ? `${path}/${saved.id}` : path,
    saved ? 'PUT' : 'POST',
    {
      request_key: saved?.request_key ?? crypto.randomUUID(),
      information,
    },
  )
}

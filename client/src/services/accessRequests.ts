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

import { request } from './auth'
import type { UseCaseActivityCreate } from './generated/use_case_activity_create'
import type { UseCaseActivityResponse } from './generated/use_case_activity_response'

export type { UseCaseActivityCreate, UseCaseActivityResponse }

// Load the selected Use Case's Activities with their effective Owners.
export function listUseCaseActivities(useCaseId: number, signal: AbortSignal) {
  return request<UseCaseActivityResponse[]>(
    `/use-cases/${useCaseId}/activities`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

// Save an Activity under the Use Case displayed by the dialog.
export function createUseCaseActivity(useCaseId: number, data: UseCaseActivityCreate) {
  return request<UseCaseActivityResponse>(`/use-cases/${useCaseId}/activities`, 'POST', data)
}

// Replace the editable details while keeping the Activity under its original Use Case.
export function updateUseCaseActivity(
  useCaseId: number,
  activityId: number,
  data: UseCaseActivityCreate,
) {
  return request<UseCaseActivityResponse>(
    `/use-cases/${useCaseId}/activities/${activityId}`,
    'PUT',
    data,
  )
}

// Remove the Activity after the editor confirms the destructive action.
export function deleteUseCaseActivity(useCaseId: number, activityId: number) {
  return request<void>(`/use-cases/${useCaseId}/activities/${activityId}`, 'DELETE')
}

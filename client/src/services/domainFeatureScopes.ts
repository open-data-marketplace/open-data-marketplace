import { request } from './auth'
import type { ExperienceScopesRead } from './generated/experience_scopes_read'
import type { ExperienceScopesUpdate } from './generated/experience_scopes_update'

// This endpoint loads both levels with the optimistic versions used by Save changes.
export const getDomainFeatureScopes = () =>
  request<ExperienceScopesRead>('/admin/experience-scopes', 'GET')

export const saveDomainFeatureScopes = (value: ExperienceScopesUpdate) =>
  request<ExperienceScopesRead>('/admin/experience-scopes', 'PUT', value)

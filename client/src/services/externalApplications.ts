import type { ApplicationApiPermissionGroup } from './generated/application_api_permission_group'
import { request } from './auth'
import type { ExternalApplicationConfiguration } from './generated/external_application_configuration'
import type { ExternalApplicationRead } from './generated/external_application_read'
import type { ExternalApplicationTokenCreate } from './generated/external_application_token_create'
import type { ExternalApplicationTokenCreated } from './generated/external_application_token_created'
import type { ExternalApplicationTokenRead } from './generated/external_application_token_read'

// Application routes share credential lifecycle rules while remaining isolated from MCP agent administration.
const path = '/admin/external-applications'
export const listApplicationApiPermissions = () =>
  request<ApplicationApiPermissionGroup[]>(`${path}/permissions`, 'GET')
export const listExternalApplications = () => request<ExternalApplicationRead[]>(path, 'GET')
export const createExternalApplication = (data: ExternalApplicationConfiguration) =>
  request<ExternalApplicationRead>(path, 'POST', data)
export const updateExternalApplication = (id: number, data: ExternalApplicationConfiguration) =>
  request<ExternalApplicationRead>(`${path}/${id}`, 'PUT', data)
export const deleteExternalApplication = (id: number) => request<void>(`${path}/${id}`, 'DELETE')
export const generateApplicationToken = (id: number, data: ExternalApplicationTokenCreate) =>
  request<ExternalApplicationTokenCreated>(`${path}/${id}/tokens`, 'POST', data)
export const rotateApplicationToken = (application: number, token: number) =>
  request<ExternalApplicationTokenCreated>(`${path}/${application}/tokens/${token}/rotate`, 'POST')
export const updateApplicationTokenExpiry = (
  application: number,
  token: number,
  data: ExternalApplicationTokenCreate,
) => request<ExternalApplicationTokenRead>(`${path}/${application}/tokens/${token}`, 'PATCH', data)
export const expireApplicationToken = (application: number, token: number) =>
  request<ExternalApplicationTokenRead>(`${path}/${application}/tokens/${token}/expire`, 'POST')
export const revokeApplicationToken = (application: number, token: number) =>
  request<void>(`${path}/${application}/tokens/${token}`, 'DELETE')
export const deleteApplicationToken = (application: number, token: number) =>
  request<void>(`${path}/${application}/tokens/${token}/entry`, 'DELETE')

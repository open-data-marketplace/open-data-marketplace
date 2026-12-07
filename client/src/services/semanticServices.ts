import { request } from './auth'
import type { SemanticServicesStatus } from './generated/semantic_services_status'
import type { SemanticSetupStatus } from './generated/semantic_setup_status'
import type { SemanticPrepareRequest } from './generated/semantic_prepare_request'

// Administrative probes and starts use the existing browser session and server-owned commands.
const path = '/admin/semantic-services'
export const getSemanticServices = () => request<SemanticServicesStatus>(path, 'GET')
export const getSemanticSetup = () => request<SemanticSetupStatus>(`${path}/setup`, 'GET')
export const prepareSemanticModel = (body: SemanticPrepareRequest) =>
  request<SemanticSetupStatus>(`${path}/prepare`, 'POST', body)
export const enableSemanticIndexing = () => request<SemanticSetupStatus>(`${path}/start`, 'POST')

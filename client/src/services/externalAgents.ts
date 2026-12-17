import type { AgentConfiguration } from './generated/agent_configuration'
import type { AgentToolOption } from './generated/agent_tool_option'
import type { AgentInvocationRead } from './generated/agent_invocation_read'
import type { ExternalAgentTokenExpiryUpdate } from './generated/external_agent_token_expiry_update'
import { request } from './auth'
import type { ExternalAgentTokenRead } from './generated/external_agent_token_read'
import type { ExternalAgentTokenCreate } from './generated/external_agent_token_create'
import type { ExternalAgentTokenCreated } from './generated/external_agent_token_created'
import type { ExternalAgentRead } from './generated/external_agent_read'
import type { ExternalAgentCredentialCreate } from './generated/external_agent_credential_create'
import type { McpReference } from './generated/mcp_reference'

// Server settings use browser sessions; agent credentials are accepted only by MCP.
const path = '/admin/external-agent-tokens'
export const listExternalAgents = () => request<ExternalAgentTokenRead[]>(path, 'GET')
export const createExternalAgent = (data: ExternalAgentTokenCreate) =>
  request<ExternalAgentTokenCreated>(path, 'POST', data)
export const revokeExternalAgent = (id: number) => request<void>(`${path}/${id}`, 'DELETE')

// Lifecycle management keeps revoked/expired tokens inactive and never returns their secrets.
export const updateExternalAgentExpiry = (id: number, data: ExternalAgentTokenExpiryUpdate) =>
  request<ExternalAgentTokenRead>(`${path}/${id}`, 'PATCH', data)
export const expireExternalAgent = (id: number) =>
  request<ExternalAgentTokenRead>(`${path}/${id}/expire`, 'POST')
export const deleteExternalAgent = (id: number) => request<void>(`${path}/${id}/entry`, 'DELETE')
export const cleanupExternalAgents = () =>
  request<ExternalAgentTokenRead[]>(`${path}/inactive`, 'DELETE')

// Identity configuration is independent of credential lifetime and rotation.
export const listAgentTools = () => request<AgentToolOption[]>(`${path}/tools`, 'GET')
export const configureExternalAgent = (id: number, data: AgentConfiguration) =>
  request<ExternalAgentTokenRead>(`${path}/${id}/configuration`, 'PUT', data)
export const rotateExternalAgent = (id: number) =>
  request<ExternalAgentTokenCreated>(`${path}/${id}/rotate`, 'POST')
export const listAgentInvocations = () => request<AgentInvocationRead[]>(`${path}/audit`, 'GET')

// Registration is independent of the compatible credential endpoints above.
const registrations = '/admin/external-agents'
export const listAgentRegistrations = () => request<ExternalAgentRead[]>(registrations, 'GET')
export const registerExternalAgent = (data: AgentConfiguration) =>
  request<ExternalAgentRead>(registrations, 'POST', data)
export const updateAgentRegistration = (id: number, data: AgentConfiguration) =>
  request<ExternalAgentRead>(`${registrations}/${id}`, 'PUT', data)
export const archiveAgentRegistration = (id: number) =>
  request<void>(`${registrations}/${id}`, 'DELETE')
export const generateRegisteredAgentCredential = (
  id: number,
  data: ExternalAgentCredentialCreate,
) => request<ExternalAgentTokenCreated>(`${registrations}/${id}/tokens`, 'POST', data)
export const getMcpReference = () => request<McpReference>('/developer/mcp-reference', 'GET')

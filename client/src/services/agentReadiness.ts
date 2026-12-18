import type { AgentReadiness } from './generated/agent_readiness'
import { request } from './auth'

export function getAgentReadiness(): Promise<AgentReadiness> {
  // Check server configuration without sending a generation request or exposing credentials.
  return request('/agent/readiness', 'GET')
}

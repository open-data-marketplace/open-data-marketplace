import type { AgentToolOption } from './agent_tool_option'

export interface McpPermissionGroup {
  label: string
  permissions: AgentToolOption[]
}

import type { AgentToolOption } from './agent_tool_option'

export interface McpToolReference {
  name: string
  description: string
  input_schema: Record<string, unknown>
  output_schema?: Record<string, unknown> | null
  annotations?: Record<string, unknown>
  permissions: AgentToolOption[]
  supported_callers: string[]
}

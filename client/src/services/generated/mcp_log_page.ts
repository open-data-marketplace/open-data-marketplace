import type { McpLogEntry } from './mcp_log_entry'

export interface McpLogPage {
  items: McpLogEntry[]
  total: number
  offset: number
  limit: number
}

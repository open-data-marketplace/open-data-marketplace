import { request } from './auth'
import type { McpLogEntry } from './generated/mcp_log_entry'
import type { McpLogPage } from './generated/mcp_log_page'

export type McpLogOptions = Pick<McpLogPage, 'offset' | 'limit'> & {
  outcome?: McpLogEntry['outcome']
  caller_kind?: McpLogEntry['caller_kind']
  actor_search?: string
  tool_search?: string
}

export function getMcpLog(options: McpLogOptions, signal?: AbortSignal) {
  // Keep caller and execution filters on the server while downloading at most one page.
  const params = new URLSearchParams({
    offset: String(options.offset),
    limit: String(options.limit),
  })
  if (options.outcome) params.set('outcome', options.outcome)
  if (options.caller_kind) params.set('caller_kind', options.caller_kind)
  if (options.actor_search) params.set('actor_search', options.actor_search)
  if (options.tool_search) params.set('tool_search', options.tool_search)
  return request<McpLogPage>(`/admin/mcp-log?${params}`, 'GET', undefined, undefined, signal)
}

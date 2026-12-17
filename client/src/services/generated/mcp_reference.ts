import type { McpPermissionGroup } from './mcp_permission_group'
import type { McpToolReference } from './mcp_tool_reference'

export interface McpReference {
  version?: number
  endpoint?: string
  groups: McpPermissionGroup[]
  tools: McpToolReference[]
}

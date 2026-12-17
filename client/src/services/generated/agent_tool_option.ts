export interface AgentToolOption {
  name: string
  label: string
  description: string
  available?: boolean
  category?: "discovery" | "products_assets" | "quality" | "governance" | "workflows" | "other"
  permission_type?: "read" | "action" | "capability" | "unclassified"
  scope?: "all_domains" | "assigned_domain" | "own_requests" | "enterprise" | "restricted" | "unspecified"
  source_tool?: string | null
  restrictions?: string[]
  required_permissions?: string[]
  required_roles?: string[]
  business_area?: string
  action?: "read" | "write" | "publish" | "unclassified"
  transport?: "mcp" | "http" | "capability"
  scope_policy?: string
  human_approval?: string[]
  confirmation?: string
}

import type { AuditSubjectLink } from './audit_subject_link'

export interface AuditExplorerEntry {
  id: number
  timestamp: string
  actor_kind: "user" | "agent" | "application" | "assistant" | "system" | "anonymous"
  user_id: number | null
  username: string | null
  email: string | null
  agent_id: number | null
  agent_name: string | null
  application_id?: number | null
  application_name?: string | null
  operation: "create" | "update" | "delete" | "import" | "publish" | "approve" | "reject" | "assign" | "unassign" | "enable" | "disable" | "revoke" | "restore" | "authenticate" | "authorize"
  object_type: string
  object_id: string
  description: string
  event_id?: string | null
  schema_version?: number
  event_category?: "mutation" | "business" | "security" | "operational" | null
  subject_type?: "user" | "data_domain" | "application_domain" | "data_product" | "use_case" | "data_use_contract" | "business_term" | "glossary" | "data_asset" | "critical_data_element" | "data_issue" | "data_quality" | "classification" | "tag" | null
  subject_id?: string | null
  changes?: Record<string, unknown> | null
  event_metadata?: Record<string, unknown> | null
  actor_id?: string | null
  on_behalf_of_user_id?: number | null
  credential_id?: string | null
  request_id?: string | null
  correlation_id?: string | null
  transaction_id?: string | null
  operation_id?: string | null
  sequence_no?: number | null
  source?: "api" | "mcp" | "import" | "worker" | "system" | "assistant" | null
  outcome?: "success" | "failure" | "denied" | null
  data_domain_id?: number | null
  application_domain_id?: number | null
  subject_label?: string | null
  actor_label: string
  subjects: AuditSubjectLink[]
}

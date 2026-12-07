export interface AuditSearch {
  q?: string
  subject_type?: "user" | "data_domain" | "application_domain" | "data_product" | "use_case" | "data_use_contract" | "business_term" | "glossary" | "data_asset" | "critical_data_element" | "data_issue" | "data_quality" | "classification" | "tag" | null
  subject_id?: string | null
  actor_kind?: "user" | "agent" | "application" | "assistant" | "system" | "anonymous" | null
  actor_id?: string | null
  operation?: "create" | "update" | "delete" | "import" | "publish" | "approve" | "reject" | "assign" | "unassign" | "enable" | "disable" | "revoke" | "restore" | "authenticate" | "authorize" | null
  source?: "api" | "mcp" | "import" | "worker" | "system" | "assistant" | null
  outcome?: "success" | "failure" | "denied" | null
  data_domain_id?: number | null
  application_domain_id?: number | null
  date_from?: string | null
  date_to?: string | null
}

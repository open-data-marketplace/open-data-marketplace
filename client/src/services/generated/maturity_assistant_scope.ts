export interface MaturityAssistantScope {
  domain_ids?: number[] | null
  domain_scope?: "direct" | "descendants"
  include_enterprise_shared?: boolean | null
  include_unassigned?: boolean | null
}

export interface DomainAssignmentSummary {
  domain_kind: "domain" | "enterprise_shared" | "unassigned"
  domain_id: number | null
  catalogs?: number
  databases?: number
  schemas?: number
}

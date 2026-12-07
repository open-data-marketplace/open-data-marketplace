export interface Attribution {
  kind: "domain" | "enterprise_shared" | "unassigned"
  domain_id?: number | null
  domain_name?: string | null
  parent_domain_id?: number | null
  parent_domain_name?: string | null
}

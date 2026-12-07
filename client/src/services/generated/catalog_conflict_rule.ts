export interface CatalogConflictRule {
  name: string
  expression: string
  match: string
  domain_kind: string
  domain_id: number | null
  filter_group_name?: string | null
}

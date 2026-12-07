export interface LogicalLinkOption {
  id: number
  name: string
  kind:
    | 'collection'
    | 'business_object'
    | 'business_attribute'
    | 'database'
    | 'schema'
    | 'table'
    | 'view'
    | 'column'
  context: string | null
  qualified_name: string | null
}

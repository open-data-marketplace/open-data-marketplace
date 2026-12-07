export interface ContainerInput {
  kind: 'catalog' | 'database' | 'schema' | 'table'
  name: string
  canonical_identity: string
  parent_identity?: string | null
}

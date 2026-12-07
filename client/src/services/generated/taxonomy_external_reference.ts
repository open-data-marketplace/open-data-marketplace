export interface TaxonomyExternalReference {
  source_uri: string
  action?: "map" | "create-reference" | "skip" | null
  saved?: boolean
  term_id?: number | null
}

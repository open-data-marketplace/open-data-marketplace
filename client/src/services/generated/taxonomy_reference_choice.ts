export interface TaxonomyReferenceChoice {
  source_uri: string
  action: "map" | "create-reference" | "skip"
  term_id?: number | null
}

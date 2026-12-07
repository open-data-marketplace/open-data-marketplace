export interface TaxonomyImportIssue {
  message: string
  resource?: string | null
  category?: "syntax" | "mapping" | "unsupported" | "information"
  subject?: string
  predicate?: string
  object?: string
  source_uri?: string
  resolution?: string
}

export interface TaxonomyPropertyPreview {
  source_uri: string
  key: string
  label: string
  kind: "object" | "datatype" | "rdf"
  domains: string[]
  ranges: string[]
  archaic: boolean
}

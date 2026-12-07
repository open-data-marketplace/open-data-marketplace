import type { JsonValue } from './json_value'

export interface ReleaseChange {
  code: string
  path: string
  category: "metadata" | "additive" | "breaking" | "unknown"
  scope: "product_metadata" | "product_interface" | "catalog_evidence" | "publication_provenance"
  before?: JsonValue
  after?: JsonValue
}

export interface SodaImportPreviewCheck {
  name: string
  asset_path: string | null
  evaluation: "new" | "already_imported" | "skipped"
  reason?: string | null
  new_rule_links?: number
  existing_rule_links?: number
  unavailable_rules?: number
}

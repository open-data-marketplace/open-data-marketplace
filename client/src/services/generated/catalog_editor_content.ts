export interface CatalogEditorContent {
  key?: string | null
  name?: string
  action?: "include" | "exclude"
  match?: "exact" | "glob" | "regex"
  expression?: string
  ids?: number[]
  names?: string[]
  domain?: string
}

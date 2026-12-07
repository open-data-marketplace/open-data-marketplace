import type { CatalogEditorContent } from './catalog_editor_content'

export interface CatalogEditorUpdate {
  revision: number
  base_policy_revision: number
  content?: CatalogEditorContent | null
}

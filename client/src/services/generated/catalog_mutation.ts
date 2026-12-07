import type { PolicyRead } from './policy_read'
import type { PolicyInput } from './policy_input'
import type { CatalogRulePreview } from './catalog_rule_preview'
import type { CatalogEditorRead } from './catalog_editor_read'

export interface CatalogMutation {
  policy: PolicyRead
  previous: PolicyInput
  impact: CatalogRulePreview
  editor?: CatalogEditorRead | null
}

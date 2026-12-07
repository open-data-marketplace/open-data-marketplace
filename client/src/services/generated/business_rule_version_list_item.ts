import type { RevisionEditor } from './revision_editor'

export interface BusinessRuleVersionListItem {
  created_at: string
  updated_at: string
  id: number
  version: number
  previous_version_id: number | null
  name: string
  status: "draft" | "published" | "retired"
  severity: "low" | "medium" | "high" | "critical"
  data_domain_id: number
  data_domain_name: string
  change_reason: string | null
  created_by: RevisionEditor
}

import type { UserDomainReference } from './user_domain_reference'
import type { RevisionEditor } from './revision_editor'
import type { BusinessRuleLogicalEntitySummary } from './business_rule_logical_entity_summary'
import type { BusinessRuleLogicalAttributeSummary } from './business_rule_logical_attribute_summary'
import type { BusinessRuleDataQualityCheckSummary } from './business_rule_data_quality_check_summary'

export interface BusinessRuleDetail {
  created_at: string
  updated_at: string
  id: number
  rule_key: string
  version: number
  previous_version_id: number | null
  name: string
  code: string
  description: string | null
  rule_type: "VALIDATION" | "DERIVATION" | "CALCULATION" | "CLASSIFICATION" | "RELATIONSHIP" | "CONSTRAINT" | "ELIGIBILITY" | "RECONCILIATION" | "TRANSFORMATION" | "OTHER"
  expression: string | null
  expression_language: string | null
  status: "draft" | "published" | "retired"
  severity: "low" | "medium" | "high" | "critical"
  change_reason: string | null
  data_domain: UserDomainReference
  owner: RevisionEditor | null
  steward: RevisionEditor | null
  created_by: RevisionEditor
  logical_entities: BusinessRuleLogicalEntitySummary[]
  logical_attributes: BusinessRuleLogicalAttributeSummary[]
  data_quality_checks: BusinessRuleDataQualityCheckSummary[]
  is_latest_version: boolean
  latest_version_id: number
  latest_version: number
}

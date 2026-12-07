import type { Criticality } from './criticality'

export interface ClassifiedResultItem {
  id: number
  title: string
  subtitle?: string | null
  description?: string | null
  domain_id?: number | null
  domain_name?: string | null
  source_system_id?: number | null
  source_system_name?: string | null
  status?: string | null
  owner_id?: number | null
  owner_name?: string | null
  entity_subtype?: string | null
  updated_at?: string | null
  entity_type: "data_asset" | "data_product" | "critical_data_element" | "tag"
  effective_classification: string
  direct_classification: string | null
  is_inherited: boolean
  criticality?: Criticality | null
}

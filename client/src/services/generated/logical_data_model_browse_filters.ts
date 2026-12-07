import type { LogicalDataModelDomainOption } from './logical_data_model_domain_option'

export interface LogicalDataModelBrowseFilters {
  domains: LogicalDataModelDomainOption[]
  statuses: ("draft" | "published" | "retired")[]
}

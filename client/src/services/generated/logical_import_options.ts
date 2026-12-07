import type { LogicalImportDomain } from './logical_import_domain'
import type { LogicalImportModel } from './logical_import_model'

export interface LogicalImportOptions {
  can_import: boolean
  domains: LogicalImportDomain[]
  application_domains: LogicalImportDomain[]
  models: LogicalImportModel[]
}

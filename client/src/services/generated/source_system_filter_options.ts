import type { SourceTypeOption } from './source_type_option'
import type { ConnectorConfiguration } from './connector_configuration'
import type { SourceSystemDataDomain } from './source_system_data_domain'

export interface SourceSystemFilterOptions {
  source_types: SourceTypeOption[]
  connector_configurations?: ConnectorConfiguration[]
  environments: string[]
  data_domains?: SourceSystemDataDomain[]
}

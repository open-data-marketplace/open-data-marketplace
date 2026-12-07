import type { ConnectorOptionChoice } from './connector_option_choice'
import type { ConnectorAuthenticationMode } from './connector_authentication_mode'
import type { ConnectorOptionField } from './connector_option_field'

export interface ConnectorConfiguration {
  code: string
  name: string
  source_types: string[]
  source_type_choices?: ConnectorOptionChoice[]
  default_port: number
  flow: "catalog_mapping" | "database" | "configuration"
  credential_kind?: "username_password" | "token"
  authentication_modes?: ConnectorAuthenticationMode[]
  authentication_option?: string | null
  default_authentication?: string | null
  review_container_kind?: "catalog" | "database" | "schema" | null
  scope_preview_supported?: boolean
  lineage_provider_selection?: boolean
  lineage_help_text?: string | null
  credential_label?: string | null
  protocol_label?: string | null
  connection_description?: string | null
  dataset_type?: "table" | "collection"
  field_type?: "column" | "field"
  database_required?: boolean
  database_label?: string | null
  database_help?: string | null
  discovery_notice?: string | null
  container_kinds?: ("catalog" | "database" | "schema")[]
  ssl_modes?: string[]
  ssl_mode_choices?: ConnectorOptionChoice[]
  default_ssl_mode?: string | null
  option_fields?: ConnectorOptionField[]
}

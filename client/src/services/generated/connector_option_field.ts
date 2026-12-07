import type { ConnectorOptionChoice } from './connector_option_choice'

export interface ConnectorOptionField {
  key: string
  label: string
  kind: "number" | "schemas" | "checkbox" | "text" | "names" | "select"
  default?: string | number | boolean | null
  minimum?: number | null
  maximum?: number | null
  help_text?: string | null
  choices?: ConnectorOptionChoice[]
  required_ssl_modes?: string[]
}

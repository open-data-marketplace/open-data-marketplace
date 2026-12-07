import type { PublicationReleaseSummary } from './publication_release_summary'
import type { DeclarationSection } from './declaration_section'
import type { PublicationCheck } from './publication_check'

export interface ReleaseYamlResponse {
  release: PublicationReleaseSummary
  yaml_text: string | null
  generated: boolean
  source_label: string
  filename: string
  unavailable_reason: string | null
  is_current: boolean
  read_only?: true
  sections: DeclarationSection[]
  checks: PublicationCheck[]
  checks_label?: "Checks at publication"
}

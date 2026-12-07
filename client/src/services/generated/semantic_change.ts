import type { JsonValue } from './json_value'
import type { Author } from './author'

export interface SemanticChange {
  change_type: string
  field: string
  before?: JsonValue
  after?: JsonValue
  actor: Author | null
  reason?: string | null
}

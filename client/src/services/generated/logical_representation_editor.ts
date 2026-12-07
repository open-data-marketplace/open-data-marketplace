import type { LogicalRepresentationOption } from './logical_representation_option'

export interface LogicalRepresentationEditor {
  version: string
  model: LogicalRepresentationOption | null
  logical: LogicalRepresentationOption | null
  logical_count: number
}

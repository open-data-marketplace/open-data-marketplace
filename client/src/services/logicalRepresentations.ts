import type { LogicalRepresentationEditor } from './generated/logical_representation_editor'
import type { LogicalRepresentationOption } from './generated/logical_representation_option'
import type { LogicalRepresentationUpdate } from './generated/logical_representation_update'

// Both reverse editors share the controls while each origin retains its own authorized API resource.
export interface LogicalRepresentationApi {
  read(identity: number, signal?: AbortSignal): Promise<LogicalRepresentationEditor>
  search(
    identity: number,
    layer: 'model' | 'logical',
    query: string,
    signal?: AbortSignal,
    modelId?: number | null,
  ): Promise<LogicalRepresentationOption[]>
  save(identity: number, data: LogicalRepresentationUpdate): Promise<LogicalRepresentationEditor>
}

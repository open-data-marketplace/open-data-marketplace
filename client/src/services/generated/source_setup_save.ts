import type { SourceSystemUpdate } from './source_system_update'
import type { SourceSystemConnectionCreate } from './source_system_connection_create'
import type { SourceSystemSyncScheduleCreate } from './source_system_sync_schedule_create'
import type { SourceLineageSettings } from './source_lineage_settings'

export interface SourceSetupSave {
  source: SourceSystemUpdate
  connection?: SourceSystemConnectionCreate | null
  schedule?: SourceSystemSyncScheduleCreate | null
  lineage?: SourceLineageSettings | null
}

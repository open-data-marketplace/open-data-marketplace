import { request } from './auth'
import type { SourceLineageSettings } from './generated/source_lineage_settings'
import type { SourceLineageRead } from './generated/source_lineage_read'
import type { LineageCapability } from './generated/lineage_capability'

// Lineage collection is source-wide configuration, distinct from delegated mapping publication.
export const getSourceLineage = (id: number) =>
  request<SourceLineageRead>(`/source-systems/${id}/lineage-settings`, 'GET')
export const setSourceLineage = (id: number, settings: SourceLineageSettings) =>
  request<SourceLineageRead>(`/source-systems/${id}/lineage-settings`, 'PUT', settings)
export const getLineageCapability = (sourceType: string) =>
  request<LineageCapability>(
    `/source-systems/lineage-capabilities/${encodeURIComponent(sourceType)}`,
    'GET',
  )

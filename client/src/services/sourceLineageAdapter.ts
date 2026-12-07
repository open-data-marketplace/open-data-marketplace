import { request } from './auth'
import type { SourceSystemSyncRunRead } from './generated/source_system_sync_run_read'
import type { RuntimeLineageTestResult } from './generated/runtime_lineage_test_result'
import type { LineageScheduleRead } from './generated/lineage_schedule_read'
import type { LineageScheduleWrite } from './generated/lineage_schedule_write'

export const testLineageAdapter = (sourceId: number, signal?: AbortSignal) =>
  // Provider checks reuse the saved Source credentials; lineage testing never imports metadata or relationships.
  request<RuntimeLineageTestResult>(
    `/source-systems/${sourceId}/lineage/test`,
    'POST',
    undefined,
    undefined,
    signal,
  )
export const extractLineage = (sourceId: number) =>
  // Lineage uses the existing durable worker queue independently from structural scans and SQL enrichment.
  request<SourceSystemSyncRunRead>(`/source-systems/${sourceId}/lineage/extract`, 'POST')
export const getLineageSchedule = (sourceId: number, signal?: AbortSignal) =>
  // The lineage schedule is persisted independently from the ordinary Source scan interval.
  request<LineageScheduleRead>(
    `/source-systems/${sourceId}/lineage/schedule`,
    'GET',
    undefined,
    undefined,
    signal,
  )
export const setLineageSchedule = (sourceId: number, schedule: LineageScheduleWrite) =>
  // Administrators save this schedule explicitly; editing it does not start a metadata or lineage scan.
  request<LineageScheduleRead>(`/source-systems/${sourceId}/lineage/schedule`, 'PUT', schedule)

import { request } from './auth'
import type { SqlWarehouseTestResult } from './generated/sql_warehouse_test_result'
import type { SourceSystemSyncRunRead } from './generated/source_system_sync_run_read'

export const testSqlWarehouse = (sourceId: number, signal?: AbortSignal) =>
  // Connection checks reuse the saved encrypted credential; clients never receive the token.
  request<SqlWarehouseTestResult>(
    `/source-systems/${sourceId}/sql-warehouse/test`,
    'POST',
    undefined,
    undefined,
    signal,
  )
export const extractSqlWarehouse = (sourceId: number) =>
  // Extraction is accepted as a durable Source job and performed by the existing workers.
  request<SourceSystemSyncRunRead>(`/source-systems/${sourceId}/sql-warehouse/extract`, 'POST')

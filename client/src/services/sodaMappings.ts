import { request } from './auth'
import type { SodaMetadataRequest } from './generated/soda_metadata_request'
import type { SodaDatasourceOption } from './generated/soda_datasource_option'
import type { SodaMappingTestResult } from './generated/soda_mapping_test_result'
import type { SodaMappingRemoval } from './generated/soda_mapping_removal'
import type { SodaImportPreview } from './generated/soda_import_preview'
import type { SodaReconciliationConfirm } from './generated/soda_reconciliation_confirm'
import type { SodaReconciliationPreview } from './generated/soda_reconciliation_preview'
import type { SodaReconciliationResult } from './generated/soda_reconciliation_result'
import type { SodaCatalogChoice } from './generated/soda_catalog_choice'
import type { SodaCatalogMappingDraft } from './generated/soda_catalog_mapping_draft'
import type { SodaCatalogMappingRead } from './generated/soda_catalog_mapping_read'
import type { SodaUnityTarget } from './generated/soda_unity_target'

export const getSodaDatasources = (data: SodaMetadataRequest) =>
  request<SodaDatasourceOption[]>('/source-systems/soda/datasources', 'POST', data)

export const getSodaUnityTargets = () =>
  request<SodaUnityTarget[]>('/source-systems/soda/target-connections', 'GET')
export const getSodaTargetCatalogs = (id: number) =>
  request<SodaCatalogChoice[]>(`/source-systems/soda/target-connections/${id}/catalogs`, 'GET')
const mappingPath = (id: number) => `/source-systems/${id}/soda/catalog-mapping`
export const getSodaCatalogMapping = (id: number) =>
  request<SodaCatalogMappingRead>(mappingPath(id), 'GET')
export const previewSodaCatalogMapping = (id: number, draft: SodaCatalogMappingDraft) =>
  request<SodaMappingTestResult>(`${mappingPath(id)}/test`, 'POST', draft)
export const saveSodaCatalogMapping = (id: number, draft: SodaCatalogMappingDraft) =>
  request<SodaCatalogMappingRead>(mappingPath(id), 'PUT', draft)
export const breakSodaCatalogMapping = (
  id: number,
  datasourceId: string,
  data: SodaMappingRemoval,
) =>
  request<SodaCatalogMappingRead>(
    `${mappingPath(id)}/${encodeURIComponent(datasourceId)}/break`,
    'POST',
    data,
  )

// Preview uses the saved datasource selection and never starts a scan.
export const getSodaImportPreview = (sourceSystemId: number, datasourceId: string) =>
  request<SodaImportPreview>(
    `/source-systems/${sourceSystemId}/soda/datasources/${encodeURIComponent(datasourceId)}/import-preview`,
    'GET',
  )

// Reconciliation uses the saved datasource and requires a separate confirmed retirement request.
const reconciliationPath = (sourceSystemId: number, datasourceId: string) =>
  `/source-systems/${sourceSystemId}/soda/datasources/${encodeURIComponent(datasourceId)}/reconciliation`

export const previewSodaReconciliation = (sourceSystemId: number, datasourceId: string) =>
  request<SodaReconciliationPreview>(
    `${reconciliationPath(sourceSystemId, datasourceId)}/preview`,
    'POST',
    {},
  )

export const retireSodaChecks = (
  sourceSystemId: number,
  datasourceId: string,
  data: SodaReconciliationConfirm,
) =>
  request<SodaReconciliationResult>(
    `${reconciliationPath(sourceSystemId, datasourceId)}/retire`,
    'POST',
    data,
  )

import { request } from './auth'
import type { DomainEditorCounts } from './generated/domain_editor_counts'
import type { DomainStatisticsOverview } from './generated/domain_statistics_overview'

// Read the complete administrator inventory with the existing authenticated browser session.
export const getDomainStatistics = () =>
  request<DomainStatisticsOverview>('/admin/domain-statistics', 'GET')

// The editor only needs the inventory attributed directly to the selected Domain.
export const getDomainEditorCounts = (id: number) =>
  request<DomainEditorCounts>(`/admin/domain-statistics/${id}`, 'GET')

import type { DataUseContractStatus } from '../../services/dataUseContracts'

export const dataUseContractStatusLabels: Record<DataUseContractStatus, string> = {
  proposed: 'Pending',
  approved: 'Approved',
  rejected: 'Rejected',
  implemented: 'Implemented',
}
export const dataUseContractStatusTones = {
  proposed: 'warning',
  approved: 'success',
  rejected: 'danger',
  implemented: 'info',
} as const

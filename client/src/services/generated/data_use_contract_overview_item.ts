import type { DataUseContractOverviewUseCase } from './data_use_contract_overview_use_case'
import type { DataUseContractActivity } from './data_use_contract_activity'
import type { DataUseContractOverviewDataProduct } from './data_use_contract_overview_data_product'
import type { DataUseContractOverviewUser } from './data_use_contract_overview_user'
import type { DataUseContractApprovalSummary } from './data_use_contract_approval_summary'
import type { DataUseContractPendingReview } from './data_use_contract_pending_review'
import type { DataUseContractOdcsSummary } from './data_use_contract_odcs_summary'
import type { DataUseContractOverviewApproval } from './data_use_contract_overview_approval'

export interface DataUseContractOverviewItem {
  id: number
  reference: string
  purpose: string
  status: "proposed" | "approved" | "rejected" | "implemented"
  use_case: DataUseContractOverviewUseCase
  use_case_activity: DataUseContractActivity
  data_products: DataUseContractOverviewDataProduct[]
  submitted_by: DataUseContractOverviewUser
  submitted_at: string
  start_date: string
  end_date: string | null
  approval_summary: DataUseContractApprovalSummary
  pending_reviews: DataUseContractPendingReview[]
  owner_approval_summary?: DataUseContractApprovalSummary
  odcs?: DataUseContractOdcsSummary
  approvals?: DataUseContractOverviewApproval[]
  requires_my_review?: boolean
  review_data_product_id?: number | null
  last_activity_at?: string | null
}

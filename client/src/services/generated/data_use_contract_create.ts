export interface DataUseContractCreate {
  purpose: string
  justification: string
  start_date: string
  end_date?: string | null
  use_case_activity_id: number
  data_product_ids: number[]
}

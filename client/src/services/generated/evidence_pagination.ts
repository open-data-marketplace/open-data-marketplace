export interface EvidencePagination {
  offset: number
  limit: number
  returned: number
  total: number
  has_more: boolean
  complete: boolean
}

import type { SubjectWrite } from './subject_write'

export interface IssueContextRequest {
  context: string
  subject: SubjectWrite
  data_domain_id?: number | null
  category?: "QUALITY" | "COVERAGE" | "SEMANTICS" | "GOVERNANCE" | "PRODUCT_CONTRACT" | "ACCESS" | null
}

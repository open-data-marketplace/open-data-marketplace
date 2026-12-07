export interface AssignmentCandidate {
  id: number
  name: string
  role: string
  domain_kind: "data_product" | "data_domain" | "application_domain"
  contexts?: string[]
  suggested?: boolean
}

import type { ApplicationDomainPerson } from './application_domain_person'

export interface ApplicationDomainCustodianAssignment {
  id: number
  role?: "data_custodian" | "data_engineer"
  created_at: string
  user: ApplicationDomainPerson
}

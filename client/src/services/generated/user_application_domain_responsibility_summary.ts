import type { ApplicationDomainReference } from './application_domain_reference'

export interface UserApplicationDomainResponsibilitySummary {
  id: number
  role: "application_domain_owner" | "data_custodian" | "data_engineer"
  role_label: string
  description: string
  application_domain: ApplicationDomainReference
}

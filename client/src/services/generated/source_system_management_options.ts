import type { ApplicationDomainReference } from './application_domain_reference'

export interface SourceSystemManagementOptions {
  can_create: boolean
  allow_no_application_domain: boolean
  application_domains: ApplicationDomainReference[]
}

export interface ManagedTechnicalResponsibility {
  role: "application_domain_owner" | "data_custodian" | "data_engineer" | "application_owner"
  role_label: string
  scope_id: number
  scope_name: string
}

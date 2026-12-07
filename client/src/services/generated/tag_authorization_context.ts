export interface TagAuthorizationContext {
  label: string
  scope_type: "platform" | "data_domain" | "application_domain"
  scope_id?: number | null
  scope_name: string
}

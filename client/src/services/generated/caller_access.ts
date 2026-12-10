export interface CallerAccess {
  caller: "anonymous" | "human" | "external_agent" | "external_application"
  permissions?: string[]
  conditions?: string[]
  domain_scope: string
  human_approval?: string[]
}

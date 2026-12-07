export interface AgentReadiness {
  ready: boolean
  reason: "ready" | "disabled" | "missing_credentials"
}

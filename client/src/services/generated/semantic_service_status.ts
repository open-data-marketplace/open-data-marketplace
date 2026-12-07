export interface SemanticServiceStatus {
  state: "running" | "stopped" | "starting" | "unavailable" | "failed" | "configured" | "not_configured"
  live: boolean
  can_start: boolean
  detail: string
}

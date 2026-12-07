export interface ReopenCommand {
  expected_version: number
  reason: string
  status: "TRIAGE" | "IN_PROGRESS"
}

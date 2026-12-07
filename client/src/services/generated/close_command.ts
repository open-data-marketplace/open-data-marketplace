export interface CloseCommand {
  expected_version: number
  reason: string
  outcome: "DUPLICATE" | "INVALID" | "WITHDRAWN"
  duplicate_of_id?: number | null
}

export interface DomainStewardAssignmentCreate {
  user_id: number
  role: "LEAD_DATA_STEWARD" | "DATA_STEWARD"
}

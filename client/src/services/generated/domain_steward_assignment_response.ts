import type { DomainStewardPersonResponse } from './domain_steward_person_response'

export interface DomainStewardAssignmentResponse {
  id: number
  role: "LEAD_DATA_STEWARD" | "DATA_STEWARD"
  created_at: string
  user: DomainStewardPersonResponse
}

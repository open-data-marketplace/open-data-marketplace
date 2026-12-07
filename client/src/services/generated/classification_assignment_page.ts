import type { AssignmentResponse } from './assignment_response'

export interface ClassificationAssignmentPage {
  items: AssignmentResponse[]
  total: number
  offset: number
  limit: number
}

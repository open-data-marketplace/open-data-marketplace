export interface NextMajorCandidate {
  version: string
  family_id: number
  predecessor_id: number
  available: boolean
  reason: string | null
}

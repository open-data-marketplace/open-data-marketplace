export interface ReadinessVerificationProgress {
  algorithm: number
  done: boolean
  sequence: number
  pass_name: string
  observations: number
  positives: number
  withheld: number
  missing: number
  restarts: number
  pending: number
  blocked_reason?: string | null
}

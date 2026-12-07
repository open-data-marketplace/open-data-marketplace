export interface IdentityValidationProgress {
  input_id: string
  version: number
  epoch: number
  pass_name: string
  units: number
  identity_rows: number
  locator_rows: number
  conflicts: number
  retries: number
  complete: boolean
}

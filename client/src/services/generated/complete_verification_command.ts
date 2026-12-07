export interface CompleteVerificationCommand {
  expected_version: number
  verification_result: "PASSED" | "FAILED"
  verification_method: "DATA_QUALITY_CHECK" | "DATA_COMPARISON" | "MANUAL_VALIDATION" | "BUSINESS_VALIDATION" | "TECHNICAL_VALIDATION" | "OTHER"
  verification_notes: string
  verification_comments?: string | null
  resolution_summary?: string | null
}

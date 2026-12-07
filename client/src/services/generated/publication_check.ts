export interface PublicationCheck {
  key: string
  label: string
  status: "passed" | "failed" | "unknown" | "initial" | "new_major"
  detail?: string | null
}

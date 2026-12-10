import type { ApplicationApiOperation } from './application_api_operation'

export interface ApplicationApiPermission {
  code: string
  label: string
  description: string
  action: "read" | "write" | "publish"
  available: boolean
  requires: string[]
  operations: ApplicationApiOperation[]
}

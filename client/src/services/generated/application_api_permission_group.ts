import type { ApplicationApiPermission } from './application_api_permission'

export interface ApplicationApiPermissionGroup {
  code: string
  label: string
  permissions: ApplicationApiPermission[]
}

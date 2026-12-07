import type { PermissionReferenceRole } from './permission_reference_role'
import type { PermissionReferenceExperience } from './permission_reference_experience'

export interface PermissionReference {
  roles: PermissionReferenceRole[]
  experiences: PermissionReferenceExperience[]
}

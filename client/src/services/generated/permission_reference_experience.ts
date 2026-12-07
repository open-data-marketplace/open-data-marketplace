import type { PermissionReferenceAction } from './permission_reference_action'
import type { PermissionReferenceApplicationAction } from './permission_reference_application_action'
import type { PermissionReferenceAgentRole } from './permission_reference_agent_role'

export interface PermissionReferenceExperience {
  label: string
  actions: PermissionReferenceAction[]
  scope_note?: string | null
  application_actions?: PermissionReferenceApplicationAction[] | null
  agent_roles?: PermissionReferenceAgentRole[] | null
}

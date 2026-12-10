import type { PermissionReferenceAction } from './permission_reference_action'

export interface HumanOperationAccess {
  rule: string
  actions: PermissionReferenceAction[]
  domain_scope: string
  requirements?: string[]
  human_approval?: string[]
  enforcement?: string
}

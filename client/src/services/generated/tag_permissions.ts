import type { TagAuthorizationContext } from './tag_authorization_context'

export interface TagPermissions {
  can_assign: boolean
  contexts: TagAuthorizationContext[]
}

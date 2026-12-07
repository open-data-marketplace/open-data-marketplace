export interface PermissionReferenceAction {
  name: string
  label: string
  grants: string[]
  conditions: Record<string, string>
  context: string | null
}

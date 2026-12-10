import type { ApplicationApiPermissionGroup } from './generated/application_api_permission_group'

// Presets pin reviewed capabilities; adding a future server capability never silently expands a preset.
export const applicationPermissionPresets = [
  { id: 'custom', label: 'Custom', essential: [], codes: [] },
  {
    id: 'reader',
    label: 'Catalogue reader',
    essential: [],
    codes: [
      'asset_read',
      'asset_relationship_read',
      'data_product_get',
      'data_product_list_releases',
      'data_product_get_release',
      'glossary_read',
      'glossary_relationship_read',
      'domain_responsibility_read',
      'lineage_read',
      'data_quality_mapping_read',
      'data_quality_check_read',
      'data_quality_result_read',
    ],
  },
  {
    id: 'publisher',
    label: 'Product publisher',
    essential: ['data_product_publish'],
    codes: [
      'asset_read',
      'data_product_get',
      'data_product_list_releases',
      'data_product_get_release',
      'data_product_publish.nominate_owner',
      'data_product_create_publication_draft',
      'data_product_validate_publication',
      'data_product_publish',
    ],
  },
  {
    id: 'quality',
    label: 'Quality provider',
    essential: ['data_quality_check_create', 'data_quality_result_publish'],
    codes: [
      'asset_read',
      'data_quality_mapping_read',
      'data_quality_check_read',
      'data_quality_result_read',
      'data_quality_check_create',
      'data_quality_result_publish',
      'data_quality_scan_submit',
      'data_quality_scan_job_read',
    ],
  },
] as const

export type ApplicationPermissionPresetId = (typeof applicationPermissionPresets)[number]['id']

export function permissionClosure(
  groups: ApplicationApiPermissionGroup[],
  code: string,
  allowed?: ReadonlySet<string>,
): string[] | null {
  // Unavailable or missing prerequisites prevent a grant; cycles terminate without losing required companions.
  const catalogue = new Map(
    groups.flatMap((group) => group.permissions).map((item) => [item.code, item]),
  )
  const result = new Set<string>()
  function add(value: string): boolean {
    // Collect only capabilities explicitly supported by this deployed catalogue and, for presets, its frozen list.
    if (result.has(value)) return true
    const permission = catalogue.get(value)
    if (!permission?.available || (allowed && !allowed.has(value))) return false
    result.add(value)
    return permission.requires.every(add)
  }
  return add(code) ? Array.from(result).sort() : null
}

export function toggleApplicationPermission(
  groups: ApplicationApiPermissionGroup[],
  selection: string[],
  code: string,
  selected: boolean,
): string[] {
  // Dependency decisions are shared by every configuration surface rather than embedded in checkbox rendering.
  const grants = new Set(selection)
  if (selected) {
    const closure = permissionClosure(groups, code)
    if (!closure) return selection
    closure.forEach((value) => grants.add(value))
  } else {
    grants.delete(code)
    const permissions = groups.flatMap((group) => group.permissions)
    let removed = true
    while (removed) {
      removed = false
      for (const permission of permissions) {
        if (
          grants.has(permission.code) &&
          permission.requires.some((required) => !grants.has(required))
        ) {
          grants.delete(permission.code)
          removed = true
        }
      }
    }
  }
  return Array.from(grants).sort()
}

export function presetApplicationPermissions(
  groups: ApplicationApiPermissionGroup[],
  id: ApplicationPermissionPresetId,
): string[] {
  // Intersect a pinned preset with current availability; future prerequisites are not implicitly granted.
  const preset = applicationPermissionPresets.find((item) => item.id === id)
  const allowed = new Set<string>(preset?.codes ?? [])
  if (preset?.essential.some((code) => permissionClosure(groups, code, allowed) === null)) return []
  const grants = new Set<string>()
  for (const code of allowed)
    permissionClosure(groups, code, allowed)?.forEach((value) => grants.add(value))
  return Array.from(grants).sort()
}

export function matchingApplicationPreset(
  groups: ApplicationApiPermissionGroup[],
  selection: string[],
): ApplicationPermissionPresetId {
  // Opening an editor may recognize a preset for display, but never changes the saved grant selection.
  if (!selection.length) return 'custom'
  return (
    applicationPermissionPresets.find((preset) => {
      const codes = presetApplicationPermissions(groups, preset.id)
      return codes.length === selection.length && codes.every((code) => selection.includes(code))
    })?.id ?? 'custom'
  )
}

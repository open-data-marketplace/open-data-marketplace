import { describe, expect, it } from 'vitest'
import type { ApplicationApiPermissionGroup } from './generated/application_api_permission_group'
import type { ApplicationApiPermission } from './generated/application_api_permission'
import {
  matchingApplicationPreset,
  permissionClosure,
  presetApplicationPermissions,
  toggleApplicationPermission,
} from './applicationPermissionSelection'

function catalogue(
  ...permissions: Partial<ApplicationApiPermission>[]
): ApplicationApiPermissionGroup[] {
  // Model only the deployed catalogue: tests never add capabilities to production authorization.
  return [
    {
      code: 'test',
      label: 'Test catalogue',
      permissions: permissions.map((permission) => ({
        code: '',
        label: 'Capability',
        description: 'Domain scoped',
        action: 'read',
        available: true,
        requires: [],
        operations: [],
        ...permission,
      })),
    },
  ]
}

describe('application capability selection', () => {
  it('selects prerequisite closures and removes transitive dependents regardless of catalogue order', () => {
    // Revoking the fundamental read must also revoke every dependent writer and publisher.
    const groups = catalogue(
      { code: 'publish', requires: ['write'] },
      { code: 'write', requires: ['read'] },
      { code: 'read' },
    )
    expect(toggleApplicationPermission(groups, [], 'publish', true)).toEqual([
      'publish',
      'read',
      'write',
    ])
    expect(
      toggleApplicationPermission(groups, ['publish', 'read', 'write'], 'read', false),
    ).toEqual([])
  })

  it('does not select unavailable capabilities or missing prerequisites', () => {
    // An unsupported prerequisite never becomes a hidden grant merely to make another selection work.
    const groups = catalogue(
      { code: 'read', available: false },
      { code: 'write', requires: ['read'] },
      { code: 'other', requires: ['missing'] },
    )
    expect(permissionClosure(groups, 'write')).toBeNull()
    expect(toggleApplicationPermission(groups, ['saved'], 'write', true)).toEqual(['saved'])
    expect(permissionClosure(groups, 'other')).toBeNull()
  })

  it('terminates cyclic prerequisite declarations without inventing authority', () => {
    // A server-reviewed companion cycle is selected as a unit and revoked together.
    const groups = catalogue({ code: 'a', requires: ['b'] }, { code: 'b', requires: ['a'] })
    expect(permissionClosure(groups, 'a')).toEqual(['a', 'b'])
    expect(toggleApplicationPermission(groups, ['a', 'b'], 'a', false)).toEqual([])
  })

  it('preserves unrelated saved grants while editing a known capability', () => {
    // An older frontend must not erase a saved capability it cannot currently describe.
    expect(
      toggleApplicationPermission(
        catalogue({ code: 'asset_read' }),
        ['saved_future_grant'],
        'asset_read',
        true,
      ),
    ).toEqual(['asset_read', 'saved_future_grant'])
  })

  it('pins reader selections instead of automatically granting future read capabilities', () => {
    // Presets are explicit convenience selections, not rules that silently widen as the catalogue grows.
    const groups = catalogue(
      { code: 'asset_read' },
      { code: 'data_product_get' },
      { code: 'new_read_capability' },
    )
    expect(presetApplicationPermissions(groups, 'reader')).toEqual([
      'asset_read',
      'data_product_get',
    ])
    expect(presetApplicationPermissions(groups, 'custom')).toEqual([])
  })

  it('never introduces an unreviewed future preset prerequisite', () => {
    // A new prerequisite requires a deliberate preset update rather than an implicit new grant.
    const groups = catalogue({ code: 'asset_read', requires: ['new_read'] }, { code: 'new_read' })
    expect(presetApplicationPermissions(groups, 'reader')).toEqual([])
  })

  it('disables purpose-specific presets when the deployed server lacks their core capability', () => {
    // A read-only deployment cannot pretend to offer Product publishing or Quality provision.
    const groups = catalogue(
      { code: 'asset_read' },
      { code: 'data_product_get' },
      { code: 'data_product_publish', available: false },
    )
    expect(presetApplicationPermissions(groups, 'publisher')).toEqual([])
    expect(presetApplicationPermissions(groups, 'quality')).toEqual([])
  })

  it('recognizes saved selections without mutating them or choosing a preset for an empty registration', () => {
    // Editor presentation has no side effects on the persisted grant array.
    const groups = catalogue({ code: 'asset_read' }, { code: 'data_product_get' })
    const selection = ['data_product_get', 'asset_read']
    expect(matchingApplicationPreset(groups, selection)).toBe('reader')
    expect(selection).toEqual(['data_product_get', 'asset_read'])
    expect(matchingApplicationPreset(groups, [])).toBe('custom')
  })
})

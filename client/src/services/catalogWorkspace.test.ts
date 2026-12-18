import { describe, expect, it } from 'vitest'
import {
  copyCatalogDraft,
  projectCatalogWorkspace,
  stageCatalogOperation,
  removeRegexCatalogRules,
  suggestCatalogRuleName,
} from './catalogWorkspace'
import { editablePolicy } from './sourceScanPolicies'
import type { CatalogWorklist } from './catalogReview'
import type { SourceSystem } from './sourceSystems'

const source: SourceSystem = {
  id: 1,
  code: 'unity',
  name: 'Unity',
  source_type: 'unity_catalog',
  is_active: true,
  environment: null,
  description: null,
  external_url: null,
  application_owner_id: null,
  data_domain_id: 9,
  asset_count: 0,
  created_at: '',
  updated_at: '',
}
function workspace(names: string[]): CatalogWorklist {
  return {
    policy: {
      id: 2,
      source_system_id: 1,
      revision: 1,
      version: 1,
      status: 'draft',
      catalog_review_enabled: true,
      default_scan_action: 'exclude',
      unmatched_domain_action: 'unassigned',
      scope_rules: [],
      domain_rules: [],
      author_id: null,
      published_at: null,
      created_at: '',
      updated_at: '',
    },
    items: names.map((name, index) => ({
      id: index + 1,
      name,
      identity: `unity://${name}`,
      state: 'needs_review',
      decision: { eligible: false, pending: true, domain_kind: 'unassigned' },
    })),
    total: names.length,
    counts: {
      all: names.length,
      needs_review: names.length,
      included: 0,
      excluded: 0,
      conflicts: 0,
      resolved: 0,
    },
    rules: [],
    domains: [],
    enabled: true,
  }
}
describe('catalog mapping working copy', () => {
  it('preserves first-pattern identity, conflict order and both analysis limits', () => {
    const snapshot = workspace([])
    const draft = editablePolicy(snapshot.policy)
    const project = () => projectCatalogWorkspace(snapshot, draft, source, true)
    expect(project().validation).toEqual([])
    const rule = {
      name: 'First',
      logical_key: 'one',
      kind: 'catalog' as const,
      match: 'exact' as const,
      pattern: 'finance',
      action: 'include' as const,
    }
    draft.scope_rules = [rule]
    expect(project().validation).toEqual([])
    // A logical mapping may have several patterns without conflicting with itself.
    draft.scope_rules.push({ ...rule, name: 'Second', pattern: 'sales' })
    expect(project().rules).toMatchObject([{ name: 'First', names: ['finance', 'sales'] }])
    expect(project().validation).toEqual([])

    // Fifteen overlapping rules produce 105 pairs. Only the first 100 are reported.
    draft.scope_rules = Array.from({ length: 15 }, (_, i) => ({
      ...rule,
      logical_key: String(i),
      name: String(i),
    }))
    const issues = project().validation ?? []
    expect(issues).toHaveLength(101)
    expect(issues[0]?.rules?.map((row) => row.name)).toEqual(['0', '1'])
    expect(issues[99]?.rules?.map((row) => row.name)).toEqual(['11', '12'])
    expect(issues[100]?.code).toBe('analysis_limit')

    // Even disjoint rules stop after 10,000 comparisons.
    draft.scope_rules = Array.from({ length: 142 }, (_, i) => ({
      ...rule,
      logical_key: String(i),
      pattern: String(i),
    }))
    expect(project().validation).toMatchObject([{ code: 'analysis_limit' }])
    draft.scope_rules.pop()
    expect(project().validation).toEqual([])
  })

  it('suggests distinct selection-based names within the 255-character limit', () => {
    expect(suggestCatalogRuleName('include', ['finance', 'reporting'], [])).toBe(
      'Include finance, reporting',
    )
    expect(suggestCatalogRuleName('exclude', ['development'], [' exclude DEVELOPMENT '])).toBe(
      'Exclude development (2)',
    )
    const catalogs = ['a'.repeat(255), 'reporting']
    const first = suggestCatalogRuleName('include', catalogs, [])
    const second = suggestCatalogRuleName('include', catalogs, [first])
    const third = suggestCatalogRuleName('include', catalogs, [first, second])
    expect(first).toHaveLength(255)
    expect(second).toHaveLength(255)
    expect(third).toHaveLength(255)
    expect(second).toMatch(/ \(2\)$/)
    expect(third).toMatch(/ \(3\)$/)
  })

  it('rejects duplicate or oversized names without rejecting an unchanged logical rule name', () => {
    const snapshot = workspace(['finance', 'reporting'])
    const operation = {
      revision: 1,
      operation: 'upsert' as const,
      rule: {
        name: 'Finance',
        action: 'include' as const,
        match: 'exact' as const,
        container_ids: [1, 2],
        domain_kind: 'unassigned' as const,
      },
    }
    const draft = stageCatalogOperation(editablePolicy(snapshot.policy), operation, snapshot.items)
    expect(() => stageCatalogOperation(draft, operation, snapshot.items)).toThrow(
      'A rule with this name already exists.',
    )
    expect(() =>
      stageCatalogOperation(
        draft,
        { ...operation, rule: { ...operation.rule, name: ' finance ' } },
        snapshot.items,
      ),
    ).toThrow('A rule with this name already exists.')
    expect(() =>
      stageCatalogOperation(
        draft,
        { ...operation, rule: { ...operation.rule, name: 'a'.repeat(256) } },
        snapshot.items,
      ),
    ).toThrow('Rule names must be 255 characters or fewer.')
    expect(
      stageCatalogOperation(
        draft,
        { ...operation, key: draft.scope_rules[0].logical_key },
        snapshot.items,
      ),
    ).toEqual(draft)
  })

  it('parses distinct comma-separated Exact literals without broadening names', () => {
    const snapshot = workspace(['system', 'systembu', 'samples'])
    const operation = {
      revision: 1,
      operation: 'upsert' as const,
      rule: {
        name: 'Platform',
        action: 'exclude' as const,
        match: 'exact' as const,
        expression: 'system, samples',
      },
    }
    const draft = stageCatalogOperation(editablePolicy(snapshot.policy), operation, snapshot.items)
    expect(draft.scope_rules.map((rule) => rule.pattern)).toEqual(['system', 'samples'])
    expect(projectCatalogWorkspace(snapshot, draft, source, true).counts).toMatchObject({
      excluded: 2,
      needs_review: 1,
    })
    for (const expression of ['system,', ',system', 'system, system']) {
      expect(() =>
        stageCatalogOperation(
          editablePolicy(snapshot.policy),
          { ...operation, rule: { ...operation.rule, expression } },
          snapshot.items,
        ),
      ).toThrow()
    }
  })

  it('allows zero-match exclusions but blocks future overlaps without self-conflicting edits', () => {
    const snapshot = workspace(['bank_siba_dev', 'bank_frtdl_dev'])
    const first = stageCatalogOperation(
      editablePolicy(snapshot.policy),
      {
        revision: 1,
        operation: 'upsert',
        rule: { name: 'Future banking', action: 'exclude', match: 'glob', expression: 'banking_*' },
      },
      snapshot.items,
    )
    const valid = projectCatalogWorkspace(snapshot, first, source, true)
    expect(valid.rules[0].matching_catalogs).toBe(0)
    expect(valid.counts).toMatchObject({ needs_review: 2, excluded: 0, conflicts: 0, resolved: 0 })
    expect(valid.validation).toEqual([])
    const second = stageCatalogOperation(
      first,
      {
        revision: 1,
        operation: 'upsert',
        rule: {
          name: 'Future tests',
          action: 'exclude',
          match: 'glob',
          expression: 'banking_test_*',
        },
      },
      snapshot.items,
    )
    const conflict = projectCatalogWorkspace(snapshot, second, source, true)
    expect(conflict.counts.conflicts).toBe(0)
    expect(conflict.validation).toEqual([
      expect.objectContaining({ code: 'rule_overlap', blocking: true }),
    ])
    const edited = stageCatalogOperation(
      first,
      {
        revision: 1,
        operation: 'upsert',
        key: first.scope_rules[0].logical_key,
        rule: {
          name: 'Edited future',
          action: 'exclude',
          match: 'glob',
          expression: 'banking_test_*',
        },
      },
      snapshot.items,
    )
    expect(projectCatalogWorkspace(snapshot, edited, source, true).validation).toEqual([])
  })

  it('blocks Exact Include and Glob Exclude overlaps without changing rule precedence', () => {
    const snapshot = workspace([
      'bank_siba_dev',
      'bank_frtdl_dev',
      'bank_mortgages_dev',
      'systembu',
    ])
    const first = stageCatalogOperation(
      editablePolicy(snapshot.policy),
      {
        revision: 1,
        operation: 'upsert',
        rule: {
          name: 'Selected Bank',
          action: 'include',
          match: 'exact',
          container_ids: [1, 2],
          domain_kind: 'domain',
          domain_id: 9,
        },
      },
      snapshot.items,
    )
    const second = stageCatalogOperation(
      first,
      {
        revision: 1,
        operation: 'upsert',
        rule: { name: 'All Bank', action: 'exclude', match: 'glob', expression: 'bank_*' },
      },
      snapshot.items,
    )
    const result = projectCatalogWorkspace(snapshot, second, source, true)
    expect(result.counts).toEqual({
      all: 4,
      needs_review: 1,
      included: 0,
      excluded: 1,
      conflicts: 2,
      resolved: 1,
    })
    expect(result.validation).toHaveLength(2)
    expect(
      result.items.filter((item) => item.state === 'excluded').map((item) => item.name),
    ).toEqual(['bank_mortgages_dev'])
  })
  it('removes Regex mappings and their linked assignment without changing other rules or the saved policy', () => {
    const draft = editablePolicy(workspace([]).policy)
    const regex = {
      name: 'Old regex',
      kind: 'catalog' as const,
      match: 'regex' as const,
      pattern: '^bank_.*',
      logical_key: 'old',
      action: 'include' as const,
    }
    const glob = {
      ...regex,
      name: 'Keep glob',
      match: 'glob' as const,
      pattern: 'finance_*',
      logical_key: 'keep',
    }
    draft.scope_rules = [regex, glob]
    draft.domain_rules = [
      { ...regex, match: 'exact', action: 'unassigned' },
      { ...glob, action: 'unassigned' },
      { ...regex, logical_key: null, action: 'unassigned' },
    ]
    const clean = removeRegexCatalogRules(draft)
    expect(clean.scope_rules).toEqual([glob])
    expect(clean.domain_rules).toEqual([{ ...glob, action: 'unassigned' }])
    expect(draft.scope_rules).toEqual([regex, glob])
    expect(draft.domain_rules).toHaveLength(3)
    expect(() =>
      stageCatalogOperation(
        clean,
        {
          operation: 'upsert',
          revision: 1,
          rule: { name: 'Rejected', match: 'regex', action: 'exclude', expression: '^bank_.*' },
        },
        [],
      ),
    ).toThrow('Choose Exact or Glob')
  })

  it.each([
    ['exact', 'bank_*', ['bank_*']],
    ['glob', 'bank_*', ['bank_*', 'bank_siba_dev', 'bank_😀']],
    ['glob', 'bank_?', ['bank_*', 'bank_😀']],
    ['glob', 'bank_*dev', ['bank_siba_dev']],
  ] as const)(
    'projects case-sensitive %s %s without broadening its matches',
    (match, expression, expected) => {
      const snapshot = workspace(['bank_*', 'bank_siba_dev', 'BANK_siba_dev', 'bank_😀', 'other'])
      const draft = stageCatalogOperation(
        editablePolicy(snapshot.policy),
        {
          revision: 1,
          operation: 'upsert',
          rule: {
            name: 'Exclude tests',
            action: 'exclude',
            match,
            expression,
          },
        },
        snapshot.items,
      )
      const result = projectCatalogWorkspace(snapshot, draft, source, true)
      expect(
        result.items.filter((item) => item.state === 'excluded').map((item) => item.name),
      ).toEqual(expected)
      expect(snapshot.counts.excluded).toBe(0)
    },
  )

  it('keeps exact selections together and replaces both halves of an inclusion without mutating Undo', () => {
    const snapshot = workspace(['bank_siba_dev', 'bank_frtdl_dev'])
    const included = stageCatalogOperation(
      editablePolicy(snapshot.policy),
      {
        revision: 1,
        operation: 'upsert',
        rule: {
          name: 'Banking',
          action: 'include',
          match: 'exact',
          container_ids: [1, 2],
          domain_kind: 'unassigned',
        },
      },
      snapshot.items,
    )
    expect(new Set(included.scope_rules.map((rule) => rule.logical_key)).size).toBe(1)
    expect(included.domain_rules).toHaveLength(2)
    expect(
      projectCatalogWorkspace(snapshot, included, source, true).items.every(
        (item) => item.state === 'included' && item.decision.domain_id == null,
      ),
    ).toBe(true)
    const previous = copyCatalogDraft(included)
    const excluded = stageCatalogOperation(
      included,
      {
        revision: 1,
        operation: 'upsert',
        key: included.scope_rules[0].logical_key,
        rule: { name: 'Exclude Banking', action: 'exclude', match: 'exact', container_ids: [1, 2] },
      },
      snapshot.items,
    )
    expect(excluded.domain_rules).toHaveLength(0)
    expect(included).toEqual(previous)
  })

  it('does not guess complex or delegated effects, even when a group has no current matches', () => {
    const snapshot = workspace(['bank_siba_dev'])
    const draft = stageCatalogOperation(
      editablePolicy(snapshot.policy),
      {
        revision: 1,
        operation: 'upsert',
        rule: {
          name: 'Banking',
          action: 'include',
          match: 'glob',
          expression: 'bank_*',
          domain_kind: 'unassigned',
        },
      },
      snapshot.items,
    )
    snapshot.delegated_rule_keys = [draft.scope_rules[0].logical_key!]
    expect(projectCatalogWorkspace(snapshot, draft, source, true)).toMatchObject({
      uncertain: true,
      counts: { needs_review: 1, included: 0 },
    })
    snapshot.delegated_rule_keys = []
    draft.scope_rules[0].match = 'regex'
    draft.domain_rules[0].match = 'regex'
    expect(projectCatalogWorkspace(snapshot, draft, source, true).uncertain).toBe(true)
    expect(projectCatalogWorkspace(snapshot, draft, source, false).items).toEqual(snapshot.items)
  })

  it('defers staged mappings into a Domain with filters to server validation', () => {
    // A new mapping identity still inherits the destination Domain's existing exclusions.
    const snapshot = workspace(['bank_new'])
    snapshot.delegated_domain_ids = [7]
    const draft = stageCatalogOperation(
      editablePolicy(snapshot.policy),
      {
        revision: 1,
        operation: 'upsert',
        rule: {
          name: 'New Banking mapping',
          action: 'include',
          match: 'exact',
          container_ids: [1],
          domain_kind: 'domain',
          domain_id: 7,
        },
      },
      snapshot.items,
    )
    expect(projectCatalogWorkspace(snapshot, draft, source, true).uncertain).toBe(true)
  })

  it('reclassifies removed delegated rules locally instead of retaining their saved decisions', () => {
    const snapshot = workspace(['bank_siba_dev', 'system'])
    snapshot.delegated_rule_keys = ['retired-banking']
    snapshot.items[0].state = 'included'
    snapshot.items[0].decision = {
      eligible: true,
      pending: false,
      filter_group_id: 7,
      domain_kind: 'domain',
      domain_id: 9,
    }
    const result = projectCatalogWorkspace(snapshot, editablePolicy(snapshot.policy), source, true)
    expect(result.uncertain).toBe(false)
    expect(result.counts).toMatchObject({ needs_review: 2, included: 0, resolved: 0 })
    expect(result.items.every((item) => item.state === 'needs_review')).toBe(true)
  })
})

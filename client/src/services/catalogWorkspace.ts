import { editablePolicy, type DraftPolicy } from './sourceScanPolicies'
import type { CatalogOperation, CatalogWorklist } from './catalogReview'
import type { CatalogItem } from './generated/catalog_item'
import type { CatalogRuleRead } from './generated/catalog_rule_read'
import type { ScopeRuleInput } from './generated/scope_rule_input'
import type { SourceSystem } from './sourceSystems'
import type { CatalogConflict } from './generated/catalog_conflict'

export function copyCatalogDraft(draft: DraftPolicy): DraftPolicy {
  return {
    ...draft,
    scope_rules: draft.scope_rules.map((rule) => ({ ...rule })),
    domain_rules: draft.domain_rules.map((rule) => ({ ...rule })),
  }
}

export function removeRegexCatalogRules(draft: DraftPolicy): DraftPolicy {
  // Retire the entire logical mapping, including its paired scope and Data Domain decisions.
  const removedKeys = new Set(
    [...draft.scope_rules, ...draft.domain_rules]
      .filter((rule) => rule.match === 'regex' && rule.logical_key)
      .map((rule) => rule.logical_key),
  )
  const next = copyCatalogDraft(draft)
  next.scope_rules = next.scope_rules.filter(
    (rule) => rule.match !== 'regex' && (!rule.logical_key || !removedKeys.has(rule.logical_key)),
  )
  next.domain_rules = next.domain_rules.filter(
    (rule) => rule.match !== 'regex' && (!rule.logical_key || !removedKeys.has(rule.logical_key)),
  )
  return next
}

export function suggestCatalogRuleName(
  action: 'include' | 'exclude',
  catalogs: string[],
  existingNames: string[],
): string {
  // Keep selection-based names readable and leave room for a unique numeric suffix.
  const base = `${action === 'include' ? 'Include' : 'Exclude'} ${catalogs.join(', ')}`
  const used = new Set(existingNames.map((name) => name.trim().toLocaleLowerCase()))
  let name = base.slice(0, 255).trimEnd()
  for (let index = 2; used.has(name.toLocaleLowerCase()); index++) {
    const suffix = ` (${index})`
    name = base.slice(0, 255 - suffix.length).trimEnd() + suffix
  }
  return name
}

export function stageCatalogOperation(
  draft: DraftPolicy,
  operation: CatalogOperation,
  inventory: CatalogItem[],
): DraftPolicy {
  if (operation.operation === 'restore') {
    if (!operation.restore) throw new Error('The previous policy is unavailable.')
    return { ...editablePolicy(), ...operation.restore }
  }
  const next = copyCatalogDraft(draft)
  if (operation.operation === 'convert') {
    next.catalog_review_enabled = true
    next.default_scan_action = 'exclude'
    return next
  }
  if (!next.catalog_review_enabled)
    throw new Error('Convert this legacy draft to catalog review before staging rules.')
  next.scope_rules = next.scope_rules.filter(
    (rule) => !operation.key || rule.logical_key !== operation.key,
  )
  next.domain_rules = next.domain_rules.filter(
    (rule) => !operation.key || rule.logical_key !== operation.key,
  )
  if (operation.operation === 'delete') return next
  const rule = operation.rule
  if (rule?.match === 'regex') throw new Error('Choose Exact or Glob for catalog mapping rules.')
  if (!rule?.name.trim()) throw new Error('Enter a rule name.')
  const ruleName = rule.name.trim()
  if (ruleName.length > 255) throw new Error('Rule names must be 255 characters or fewer.')
  if (
    [...next.scope_rules, ...next.domain_rules].some(
      (existing) => existing.name.trim().toLocaleLowerCase() === ruleName.toLocaleLowerCase(),
    )
  )
    throw new Error('A rule with this name already exists. Enter a different rule name.')
  if (rule.action === 'include' && !rule.domain_kind)
    throw new Error('Choose a Data Domain, Enterprise shared or Unassigned.')
  const names = rule.container_ids?.length
    ? rule.container_ids.map((id) => {
        const catalog = inventory.find((item) => item.id === id)
        if (!catalog) throw new Error('A selected catalog is no longer in the inventory.')
        return catalog.name
      })
    : rule.names?.length
      ? rule.names
      : rule.match === 'exact'
        ? (rule.expression ?? '').split(',').map((name) => name.trim())
        : [rule.expression ?? '']
  if (names.some((name) => !name.trim())) throw new Error('Enter a catalog name or expression.')
  if (new Set(names).size !== names.length) throw new Error('Exact catalog names must be distinct.')
  const key = operation.key ?? crypto.randomUUID()
  for (const name of names) {
    const target: ScopeRuleInput = {
      name: ruleName,
      kind: 'catalog',
      match: rule.match ?? 'exact',
      pattern: name,
      enabled: true,
      logical_key: key,
      action: rule.action,
    }
    next.scope_rules.push(target)
    if (rule.action === 'include' && rule.domain_kind)
      next.domain_rules.push({
        ...target,
        action: rule.domain_kind,
        domain_id: rule.domain_id,
      })
  }
  return next
}

function simpleMatch(rule: ScopeRuleInput, name: string): boolean | undefined {
  if (rule.enabled === false || rule.kind !== 'catalog') return false
  if (rule.parent_identity) return undefined
  if (rule.match === 'exact') return rule.pattern === name
  // Only literal/star/question globs have identical, bounded browser and scanner semantics.
  if (rule.match !== 'glob' || /[[\]]/.test(rule.pattern)) return undefined
  const pattern = [...rule.pattern],
    characters = [...name]
  let p = 0,
    n = 0,
    star = -1,
    retry = 0
  while (n < characters.length) {
    if (pattern[p] === '?' || pattern[p] === characters[n]) {
      p++
      n++
    } else if (pattern[p] === '*') {
      star = p++
      retry = n
    } else if (star >= 0) {
      p = star + 1
      n = ++retry
    } else return false
  }
  while (pattern[p] === '*') p++
  return p === pattern.length
}

function futureOverlap(left: ScopeRuleInput, right: ScopeRuleInput) {
  // Analyze the common full-name Glob grammar without inventing catalogs or trusting finite inventory.
  if (left.match === 'exact')
    return { overlaps: simpleMatch(right, left.pattern), name: left.pattern }
  if (right.match === 'exact')
    return { overlaps: simpleMatch(left, right.pattern), name: right.pattern }
  if (left.match !== 'glob' || right.match !== 'glob' || /[[\]]/.test(left.pattern + right.pattern))
    return { overlaps: undefined }
  const a = [...left.pattern],
    b = [...right.pattern]
  const pending: [number, number, string][] = [[0, 0, '']]
  const seen = new Map<string, number>()
  while (pending.length) {
    const [i, j, name] = pending.shift()!
    const length = [...name].length
    const state = `${i}:${j}:${!!length}`
    if ((seen.get(state) ?? Infinity) <= length) continue
    seen.set(state, length)
    if (seen.size > 4096) return { overlaps: undefined }
    if (i === a.length && j === b.length) {
      if (length) return { overlaps: true, name }
      continue
    }
    if (a[i] === '*') pending.push([i + 1, j, name])
    if (b[j] === '*') pending.push([i, j + 1, name])
    if (i === a.length || j === b.length || length >= 255) continue
    const x = a[i],
      y = b[j]
    if (x !== '*' && x !== '?' && y !== '*' && y !== '?' && x !== y) continue
    const char = x !== '*' && x !== '?' ? x : y !== '*' && y !== '?' ? y : 'a'
    pending.push([x === '*' ? i : i + 1, y === '*' ? j : j + 1, name + char])
  }
  return { overlaps: false }
}

function draftConflicts(draft: DraftPolicy, inventory: CatalogItem[]): CatalogConflict[] {
  const issues: CatalogConflict[] = []
  if (!draft.catalog_review_enabled) return issues
  const rules = draft.scope_rules.filter(
    (rule) => rule.enabled !== false && rule.kind === 'catalog' && !rule.parent_identity,
  )
  let checked = 0
  // Review pairs in draft order so the first conflicts survive the analysis cap.
  for (const [index, left] of rules.entries()) {
    for (const right of rules.slice(index + 1)) {
      if (left.logical_key && left.logical_key === right.logical_key) continue
      if (++checked > 10000 || issues.length >= 100)
        return [
          ...issues,
          {
            code: 'analysis_limit',
            message:
              'Too many interacting catalog rules. Consolidate the rules and validate again.',
            rules: [],
            example_catalogs: [],
            blocking: true,
          },
        ]
      const overlap = futureOverlap(left, right)
      if (overlap.overlaps === false) continue
      issues.push({
        code: overlap.overlaps ? 'rule_overlap' : 'uncertain_overlap',
        message:
          'Distinct catalog rules overlap or cannot be proven disjoint. Narrow or remove a rule before publication.',
        rules: [left, right].map((rule) => ({
          name: rule.name,
          expression: rule.pattern,
          match: rule.match ?? 'exact',
          domain_kind: rule.action,
          domain_id: null,
        })),
        example_catalogs: inventory
          .filter((item) => simpleMatch(left, item.name) && simpleMatch(right, item.name))
          .slice(0, 5)
          .map((item) => item.name),
        possible_name: overlap.overlaps ? overlap.name : null,
        blocking: true,
      })
    }
  }
  return issues
}

export function projectCatalogWorkspace(
  snapshot: CatalogWorklist,
  draft: DraftPolicy,
  source: SourceSystem,
  changed: boolean,
) {
  // Projections are advisory; complex patterns and delegation stay server-owned.
  const scopes = draft.scope_rules
  // The first pattern supplies the display name for each nonempty logical mapping.
  const groups = new Map<string, [ScopeRuleInput, ...ScopeRuleInput[]]>()
  for (const rule of scopes) {
    if (!rule.logical_key) continue
    const group = groups.get(rule.logical_key)
    if (group) group.push(rule)
    else groups.set(rule.logical_key, [rule])
  }
  const rules: CatalogRuleRead[] = [...groups].map(([key, entries]) => {
    const first = entries[0]
    const domain = draft.domain_rules.find((rule) => rule.logical_key === key)
    const matches = snapshot.items.map((item) =>
      entries.map((rule) => simpleMatch(rule, item.name)),
    )
    return {
      key,
      name: first.name,
      action: first.action,
      match: first.match ?? 'exact',
      expression: first.pattern,
      names: entries.map((rule) => rule.pattern),
      domain_kind: domain?.action,
      domain_id: domain?.domain_id,
      matching_catalogs: matches.some((row) => row.includes(undefined))
        ? -1
        : matches.filter((row) => row.includes(true)).length,
    }
  })
  let uncertain = false
  const complex = [...scopes, ...draft.domain_rules].some(
    (rule) => !rule.logical_key || rule.match === 'regex' || /[[\]]/.test(rule.pattern),
  )
  const items = snapshot.items.map((item): CatalogItem => {
    if (!changed) return item
    const matching = scopes.filter((rule) => simpleMatch(rule, item.name) === true)
    const excluded = matching.some((rule) => rule.action === 'exclude')
    const overlap =
      draft.catalog_review_enabled && new Set(matching.map((rule) => rule.logical_key)).size > 1
    if (overlap || excluded)
      return {
        ...item,
        state: overlap ? 'conflicts' : 'excluded',
        decision: {
          ...item.decision,
          eligible: false,
          conflict: overlap,
          pending: false,
          platform_locked: excluded,
          explanation: [
            overlap
              ? `Overlapping catalog rules: ${matching.map((rule) => rule.name).join(', ')}`
              : 'Pending source exclusion; review and publish to activate.',
          ],
        },
      }
    if (
      complex ||
      // Domain filters remain authoritative when staged mappings move catalogs into their scope.
      (!!item.decision.filter_group_id && matching.length > 0) ||
      draft.domain_rules.some(
        (rule) =>
          rule.domain_id != null &&
          snapshot.delegated_domain_ids?.includes(rule.domain_id) &&
          matching.some((scope) => scope.logical_key === rule.logical_key),
      ) ||
      matching.some(
        (rule) => rule.logical_key && snapshot.delegated_rule_keys?.includes(rule.logical_key),
      ) ||
      (!snapshot.delegated_rule_keys && item.decision.filter_group_id && matching.length > 0) ||
      !draft.catalog_review_enabled
    ) {
      uncertain = true
      return item
    }
    const domains = draft.domain_rules.filter((rule) =>
      matching.some(
        (scope) => scope.logical_key === rule.logical_key && scope.pattern === rule.pattern,
      ),
    )
    const outcomes = new Set(domains.map((rule) => `${rule.action}:${rule.domain_id ?? ''}`))
    const conflict = outcomes.size > 1
    const included =
      !conflict && matching.some((rule) => rule.action === 'include') && domains.length > 0
    const domain = domains[0]
    return {
      ...item,
      state: conflict ? 'conflicts' : included ? 'included' : 'needs_review',
      decision: {
        eligible: included,
        pending: !included,
        conflict,
        domain_kind: conflict
          ? 'unassigned'
          : (domain?.action ??
            (draft.unmatched_domain_action === 'unassigned'
              ? 'unassigned'
              : source.data_domain_id
                ? 'domain'
                : 'enterprise_shared')),
        domain_id: conflict
          ? null
          : domain
            ? domain.domain_id
            : draft.unmatched_domain_action === 'unassigned'
              ? null
              : source.data_domain_id,
        explanation: ['Local policy projection; review and publish to activate.'],
      },
    }
  })
  const counts = {
    all: items.length,
    needs_review: 0,
    included: 0,
    excluded: 0,
    conflicts: 0,
    resolved: 0,
  }
  for (const item of items) {
    if (item.state !== 'all') counts[item.state]++
  }
  counts.resolved = counts.included + counts.excluded
  return {
    ...snapshot,
    items,
    counts,
    rules: changed ? rules : snapshot.rules,
    validation: changed ? draftConflicts(draft, items) : snapshot.validation,
    uncertain,
    enabled: draft.catalog_review_enabled,
  }
}

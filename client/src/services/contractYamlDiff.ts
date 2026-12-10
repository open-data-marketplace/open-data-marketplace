import type { DeclarationSection } from './generated/declaration_section'

export interface YamlDiffRow {
  kind: 'unchanged' | 'removed' | 'added'
  text: string
  oldLine: number | null
  newLine: number | null
  group: number | null
  parts: { text: string; changed: boolean }[]
  section: string | null
}
export interface YamlDiff {
  rows: YamlDiffRow[]
  groups: number[]
  additions: number
  removals: number
  coarse: boolean
  finalNewline: 'added' | 'removed' | null
}

export function yamlLines(text: string): string[] {
  // Line endings do not change declaration meaning; the final terminator is tracked separately.
  if (!text) return []
  const lines = text.replace(/\r\n?/g, '\n').split('\n')
  if (lines[lines.length - 1] === '') lines.pop()
  return lines
}

function sectionAt(sections: DeclarationSection[], line: number | null): string | null {
  // Only explicit, unambiguous anchors can attribute a change to a declaration section.
  if (line === null) return null
  const preceding = sections.filter((section) => section.line > 0 && section.line <= line)
  const last = preceding[preceding.length - 1]
  return last && preceding.filter((section) => section.line === last.line).length === 1
    ? last.key
    : null
}

function alignLines(old: string[], next: string[]): YamlDiffRow['kind'][] | null {
  // Myers alignment budgets edits rather than document area, keeping sparse contract changes precise.
  const trace: Int32Array[] = []
  let work = 0
  for (let depth = 0; depth <= old.length + next.length; depth++) {
    if ((depth + 1) ** 2 > 1_000_000) return null
    const frontier = new Int32Array(2 * depth + 1)
    const previous = trace[depth - 1]
    for (let diagonal = -depth; diagonal <= depth; diagonal += 2) {
      if (++work > 1_000_000) return null
      let x =
        depth === 0
          ? 0
          : diagonal === -depth ||
              (diagonal !== depth && previous[diagonal + depth - 2] < previous[diagonal + depth])
            ? previous[diagonal + depth]
            : previous[diagonal + depth - 2] + 1
      let y = x - diagonal
      while (x < old.length && y < next.length && old[x] === next[y]) {
        if (++work > 1_000_000) return null
        x++
        y++
      }
      frontier[diagonal + depth] = x
      if (x >= old.length && y >= next.length) {
        // Recover the exact retained lines and edits without interpreting or rewriting YAML.
        const aligned: YamlDiffRow['kind'][] = []
        for (let step = depth; step > 0; step--) {
          const prior = trace[step - 1]
          const k = x - y
          const priorK =
            k === -step || (k !== step && prior[k + step - 2] < prior[k + step]) ? k + 1 : k - 1
          const priorX = prior[priorK + step - 1]
          const priorY = priorX - priorK
          while (x > priorX && y > priorY) {
            aligned.push('unchanged')
            x--
            y--
          }
          if (x === priorX) {
            aligned.push('added')
            y--
          } else {
            aligned.push('removed')
            x--
          }
        }
        while (x > 0 && y > 0) {
          aligned.push('unchanged')
          x--
          y--
        }
        return aligned.reverse()
      }
    }
    trace.push(frontier)
  }
  return null
}

export function contractYamlDiff(
  before: string,
  after: string,
  baseSections: DeclarationSection[] = [],
  targetSections: DeclarationSection[] = [],
): YamlDiff {
  // Trim shared edges before aligning the changed middle; large similar declarations stay cheap.
  const old = yamlLines(before)
  const next = yamlLines(after)
  let start = 0
  while (start < old.length && start < next.length && old[start] === next[start]) start++
  let end = 0
  while (
    end < old.length - start &&
    end < next.length - start &&
    old[old.length - 1 - end] === next[next.length - 1 - end]
  )
    end++
  const a = old.slice(start, old.length - end)
  const b = next.slice(start, next.length - end)
  const alignment = alignLines(a, b)
  const coarse = alignment === null
  const rows: YamlDiffRow[] = []
  const groups: number[] = []
  let oldLine = 0
  let newLine = 0
  let previousKind: YamlDiffRow['kind'] = 'unchanged'
  const sortedBase = [...baseSections].sort((x, y) => x.line - y.line)
  const sortedTarget = [...targetSections].sort((x, y) => x.line - y.line)
  const push = (kind: YamlDiffRow['kind'], text: string) => {
    // Consecutive additions/removals form one navigable change, regardless of its number of lines.
    if (kind !== 'unchanged' && previousKind === 'unchanged') groups.push(rows.length)
    const oldNumber = kind === 'added' ? null : ++oldLine
    const newNumber = kind === 'removed' ? null : ++newLine
    rows.push({
      kind,
      text,
      oldLine: oldNumber,
      newLine: newNumber,
      group: kind === 'unchanged' ? null : groups.length - 1,
      section:
        kind === 'removed' ? sectionAt(sortedBase, oldNumber) : sectionAt(sortedTarget, newNumber),
      parts: [{ text, changed: false }],
    })
    previousKind = kind
  }
  for (let index = 0; index < start; index++) push('unchanged', old[index])
  let i = 0
  let j = 0
  if (alignment === null) {
    // Truly expensive rewrites remain bounded and explicitly coarse, with every source line retained.
    for (const text of a) push('removed', text)
    for (const text of b) push('added', text)
  } else {
    for (const kind of alignment) {
      if (kind === 'added') push(kind, b[j++])
      else {
        push(kind, a[i++])
        if (kind === 'unchanged') j++
      }
    }
  }
  for (let index = old.length - end; index < old.length; index++) push('unchanged', old[index])
  // Paired lines emphasize changed words using shared word boundaries, with a strict per-line budget.
  for (let group = 0; group < groups.length; group++) {
    const changed = rows
      .slice(groups[group], groups[group + 1] ?? rows.length)
      .filter((row) => row.group === group)
    const removed = changed.filter((row) => row.kind === 'removed')
    const added = changed.filter((row) => row.kind === 'added')
    removed.forEach((row, index) => {
      const pair = added[index]
      if (!pair) return
      if (row.text.length + pair.text.length > 512) return
      const oldTokens = row.text.match(/\s+|[\p{L}\p{N}_]+|[^\s\p{L}\p{N}_]/gu) ?? []
      const newTokens = pair.text.match(/\s+|[\p{L}\p{N}_]+|[^\s\p{L}\p{N}_]/gu) ?? []
      let prefix = 0
      while (
        prefix < oldTokens.length &&
        prefix < newTokens.length &&
        oldTokens[prefix] === newTokens[prefix]
      )
        prefix++
      let suffix = 0
      while (
        suffix < oldTokens.length - prefix &&
        suffix < newTokens.length - prefix &&
        oldTokens[oldTokens.length - 1 - suffix] === newTokens[newTokens.length - 1 - suffix]
      )
        suffix++
      const spans = (tokens: string[]) =>
        [
          { text: tokens.slice(0, prefix).join(''), changed: false },
          { text: tokens.slice(prefix, tokens.length - suffix).join(''), changed: true },
          { text: tokens.slice(tokens.length - suffix).join(''), changed: false },
        ].filter((part) => part.text)
      row.parts = spans(oldTokens)
      pair.parts = spans(newTokens)
    })
  }
  const oldTerminator = /[\r\n]$/.test(before)
  const newTerminator = /[\r\n]$/.test(after)
  const finalNewline = oldTerminator === newTerminator ? null : newTerminator ? 'added' : 'removed'
  // A newline-only edit still has a real navigable position, without adding fictitious YAML lines.
  if (finalNewline && !groups.length) groups.push(Math.max(0, rows.length - 1))
  return {
    rows,
    groups,
    additions: rows.filter((row) => row.kind === 'added').length,
    removals: rows.filter((row) => row.kind === 'removed').length,
    coarse,
    finalNewline,
  }
}

export function odcsSections(text: string): DeclarationSection[] {
  // Persisted ODCS top-level keys provide trustworthy anchors without parsing or rewriting the artifact.
  const labels: Record<string, string> = {
    schema: 'Data assets',
    dataProducts: 'Data products',
    accessPolicies: 'Access policies',
    obligations: 'Obligations',
    customProperties: 'Marketplace properties',
    team: 'Ownership',
    roles: 'Roles',
    support: 'Support',
    slaProperties: 'Service levels',
    price: 'Pricing',
    terms: 'Terms',
    description: 'Description',
    version: 'Contract version',
  }
  const result: DeclarationSection[] = []
  let topLevel = ''
  yamlLines(text).forEach((line, index) => {
    const key = /^([A-Za-z_][A-Za-z0-9_]*):/.exec(line)?.[1]
    if (!key) {
      // The generated Marketplace extension has separate inventory, policy and effective lists.
      if (topLevel === 'customProperties') {
        const bundleSection = /^ {4}(bundles|effective_bundles):|^ {6}(bundles):/.exec(line)
        if (bundleSection) {
          const section = bundleSection[2] ? 'bundle_decisions' : bundleSection[1]
          const label =
            section === 'bundle_decisions'
              ? 'Bundle decisions'
              : section === 'effective_bundles'
                ? 'Effective knowledge bundles'
                : 'Bundle inventory'
          if (!result.some((item) => item.key === section))
            result.push({ key: section, label, line: index + 1 })
        }
      }
      return
    }
    topLevel = key
    const label = labels[key]
    if (label) result.push({ key, label, line: index + 1 })
    else if (!result.length)
      result.push({ key: 'general', label: 'General information', line: index + 1 })
  })
  return result
}

// Highlight keys without interpreting persisted YAML as markup or changing its whitespace.
export function yamlParts(line: string) {
  const match = /^(\s*(?:-\s+)?)([^:#]+:)(.*)$/.exec(line)
  return match
    ? { prefix: match[1], key: match[2], value: match[3] }
    : { prefix: '', key: '', value: line }
}

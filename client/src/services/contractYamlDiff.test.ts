import { describe, expect, it } from 'vitest'
import { contractYamlDiff, odcsSections, yamlLines } from './contractYamlDiff'

describe('immutable contract YAML comparison', () => {
  it.each([
    ['', 'a\n', 1, 0],
    ['a\n', '', 0, 1],
    ['x: old\n', 'x: new\n', 1, 1],
    ['x:\n  a: 1\n', 'x:\n    a: 1\n', 1, 1],
    ['a\na\nb\n', 'a\nb\na\n', 1, 1],
    ['a\n\nb\n', 'a\nb\n', 0, 1],
    ['# old\na\n', '# new\na\n', 1, 1],
    ['a\r\nb\r\n', 'a\nb\n', 0, 0],
    ['', '', 0, 0],
  ])('compares exact lines: %j → %j', (before, after, additions, removals) => {
    // Both source documents can be reconstructed from the text rows without diff annotations.
    const diff = contractYamlDiff(before, after)
    expect(diff.additions).toBe(additions)
    expect(diff.removals).toBe(removals)
    expect(diff.rows.filter((row) => row.kind !== 'added').map((row) => row.text)).toEqual(
      yamlLines(before),
    )
    expect(diff.rows.filter((row) => row.kind !== 'removed').map((row) => row.text)).toEqual(
      yamlLines(after),
    )
    for (const row of diff.rows) expect(row.parts.map((part) => part.text).join('')).toBe(row.text)
  })
  it('emphasizes changed words while retaining surrounding YAML', () => {
    const diff = contractYamlDiff('name: old value\n', 'name: new value\n')
    expect(diff.rows[0].parts.some((part) => part.changed && part.text.includes('old'))).toBe(true)
    expect(diff.rows[1].parts.some((part) => part.changed && part.text.includes('new'))).toBe(true)
  })
  it('tracks final newline edits separately from line additions', () => {
    expect(contractYamlDiff('a', 'a\n')).toMatchObject({
      finalNewline: 'added',
      additions: 0,
      removals: 0,
      groups: [0],
    })
    expect(contractYamlDiff('a\n', 'a').finalNewline).toBe('removed')
  })
  it('attributes removed sections using the base and added sections using the target', () => {
    const before = 'name: a\nschema:\n  old: true\nterms:\n  rule: old\n'
    const after = 'name: b\nschema:\n  new: true\nterms:\n  rule: new\n'
    const diff = contractYamlDiff(before, after, odcsSections(before), odcsSections(after))
    expect(diff.rows.filter((row) => row.kind === 'removed').map((row) => row.section)).toEqual([
      'general',
      'schema',
      'terms',
    ])
    expect(diff.rows.filter((row) => row.kind === 'added').map((row) => row.section)).toEqual([
      'general',
      'schema',
      'terms',
    ])
  })
  it('does not invent section attribution before an anchor or at duplicate anchors', () => {
    const diff = contractYamlDiff(
      'x\ny',
      'z\nw',
      [],
      [
        { key: 'a', label: 'A', line: 2 },
        { key: 'b', label: 'B', line: 2 },
      ],
    )
    expect(diff.rows.every((row) => row.section === null)).toBe(true)
  })
  it('bounds large rewrite alignment and long-line highlighting while preserving every line', () => {
    const before = Array.from({ length: 1100 }, (_, index) => `old: ${index}`).join('\n')
    const after = Array.from({ length: 1100 }, (_, index) => `new: ${index}`).join('\n')
    expect(contractYamlDiff(before, after)).toMatchObject({
      coarse: true,
      additions: 1100,
      removals: 1100,
    })
    expect(contractYamlDiff('a'.repeat(10000), 'b'.repeat(10000)).rows[0].text).toHaveLength(10000)
  })
  it('keeps large unchanged context out of the alignment budget', () => {
    const shared = 'unchanged\n'.repeat(10000)
    expect(contractYamlDiff(`${shared}old\n${shared}`, `${shared}new\n${shared}`)).toMatchObject({
      coarse: false,
      additions: 1,
      removals: 1,
      groups: [10000],
    })
  })
  it('aligns sparse edits across a large contract without marking retained schema as changed', () => {
    // Two exclusions near the start and a revision label at the end must not turn the schema into a rewrite.
    const old = Array.from({ length: 3039 }, (_, index) => `  retained_${index}: true`)
    const next = [...old]
    for (const index of [10, 12, 70, 72, 3038]) next[index] = `  changed_${index}: true`
    next.splice(8, 0, ...Array.from({ length: 90 }, (_, index) => `  effective_${index}: true`))
    for (const [before, after, additions, removals] of [
      [old.join('\n'), next.join('\n'), 95, 5],
      [next.join('\n'), old.join('\n'), 5, 95],
    ] as const) {
      const diff = contractYamlDiff(before, after)
      expect(diff).toMatchObject({ coarse: false, additions, removals })
      expect(diff.rows.filter((row) => row.kind !== 'added').map((row) => row.text)).toEqual(
        yamlLines(before),
      )
      expect(diff.rows.filter((row) => row.kind !== 'removed').map((row) => row.text)).toEqual(
        yamlLines(after),
      )
    }
  })
  it('aligns distant exclusions among repeated YAML policy lines', () => {
    // Repeated keys and values must retain their exact order and both excluded column identities.
    const old = Array.from({ length: 1200 }, (_, index) => [
      `- column_asset_id: ${index}`,
      '  action: include',
      '  reason: Requested by the consumer',
    ]).flat()
    const next = [...old]
    next[1] = '  action: exclude'
    next[next.length - 2] = '  action: exclude'
    expect(contractYamlDiff(old.join('\n'), next.join('\n'))).toMatchObject({
      coarse: false,
      additions: 2,
      removals: 2,
      groups: [1, next.length - 1],
    })
  })
})

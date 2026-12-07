import { describe, expect, it } from 'vitest'
import { diffRevisionText } from './revisionTextDiff'

describe('diffRevisionText', () => {
  it('shows a reworded phrase as deleted text followed by added text', () => {
    expect(
      diffRevisionText(
        'A software solution used to support business or operational capabilities.',
        'A software solution used to support business processes and operational capabilities, including the services and data they depend on.',
      ),
    ).toEqual([
      { kind: 'unchanged', text: 'A software solution used to support ' },
      { kind: 'deleted', text: 'business or operational capabilities' },
      {
        kind: 'added',
        text: 'business processes and operational capabilities, including the services and data they depend on',
      },
      { kind: 'unchanged', text: '.' },
    ])
  })

  it('reports pure additions and deletions', () => {
    expect(diffRevisionText('Customer account.', 'Customer bank account.')).toEqual([
      { kind: 'unchanged', text: 'Customer ' },
      { kind: 'added', text: 'bank ' },
      { kind: 'unchanged', text: 'account.' },
    ])
    expect(diffRevisionText('The active customer.', 'The customer.')).toEqual([
      { kind: 'unchanged', text: 'The ' },
      { kind: 'deleted', text: 'active ' },
      { kind: 'unchanged', text: 'customer.' },
    ])
  })

  it('keeps paragraph breaks and punctuation unchanged', () => {
    const segments = diffRevisionText('First line.\n\nSecond line.', 'First line.\n\nSecond rule.')
    expect(segments).toEqual([
      { kind: 'unchanged', text: 'First line.\n\nSecond ' },
      { kind: 'deleted', text: 'line' },
      { kind: 'added', text: 'rule' },
      { kind: 'unchanged', text: '.' },
    ])
    expect(segments.map((segment) => segment.text).join('')).not.toContain('undefined')
  })

  it('returns unchanged text when both revisions are identical', () => {
    expect(diffRevisionText('Same text.', 'Same text.')).toEqual([
      { kind: 'unchanged', text: 'Same text.' },
    ])
  })

  it('does not bridge edits across a sentence boundary', () => {
    expect(diffRevisionText('Alpha one. Beta two.', 'Gamma one. Delta two.')).toEqual([
      { kind: 'deleted', text: 'Alpha' },
      { kind: 'added', text: 'Gamma' },
      { kind: 'unchanged', text: ' one. ' },
      { kind: 'deleted', text: 'Beta' },
      { kind: 'added', text: 'Delta' },
      { kind: 'unchanged', text: ' two.' },
    ])
  })
})

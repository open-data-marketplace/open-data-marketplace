// Revision text comparison: shows how a Business Term description was reworded
// between two revisions as unchanged, deleted and added passages.

export type TextDiffKind = 'unchanged' | 'deleted' | 'added'

export interface TextDiffSegment {
  kind: TextDiffKind
  text: string
}

type Operation = { kind: TextDiffKind; tokens: string[] }

// Words, whitespace runs (including paragraph breaks) and punctuation are
// compared separately so punctuation and line breaks stay where they belong.
const TOKEN = /[\p{L}\p{N}_'’-]+|\s+|[^\p{L}\p{N}_'’\s-]/gu
const isWord = (token: string) => /[\p{L}\p{N}]/u.test(token)
const isSpace = (token: string) => /^\s+$/.test(token)
const isBreak = (token: string) => /\n/.test(token) || /^[.!?;:]$/.test(token)

// Unchanged passages of at most this many words between two edits are folded
// into one reworded phrase, so readers see "old phrase → new phrase".
const BRIDGE_WORDS = 2

function tokenize(text: string): string[] {
  return text.match(TOKEN) ?? []
}

// Alignment and grouping operate on dense sequences. An internal gap must never become revision text.
function itemAt<T>(items: ArrayLike<T>, index: number): T {
  const item = items[index]
  if (item === undefined) throw new RangeError('Missing revision comparison item')
  return item
}

function longestCommonSubsequence(before: string[], after: string[]): Operation[] {
  // Classic dynamic programming alignment over tokens; descriptions are short.
  const rows = before.length
  const columns = after.length
  const lengths = Array.from({ length: rows + 1 }, () => new Uint32Array(columns + 1))
  for (let i = rows - 1; i >= 0; i -= 1) {
    // The extra row and column represent an empty suffix on either side.
    const row = itemAt(lengths, i)
    const below = itemAt(lengths, i + 1)
    for (let j = columns - 1; j >= 0; j -= 1) {
      row[j] =
        before[i] === after[j]
          ? itemAt(below, j + 1) + 1
          : Math.max(itemAt(below, j), itemAt(row, j + 1))
    }
  }
  // Compare the remaining suffix lengths to preserve the original tie-breaking order.
  const lengthAt = (row: number, column: number) => itemAt(itemAt(lengths, row), column)
  const operations: Operation[] = []
  const push = (kind: TextDiffKind, token: string) => {
    const last = operations[operations.length - 1]
    if (last?.kind === kind) last.tokens.push(token)
    else operations.push({ kind, tokens: [token] })
  }
  let i = 0
  let j = 0
  while (i < rows || j < columns) {
    // One side may be exhausted. Prefer deletion when both paths have the same length.
    const oldToken = before[i]
    const newToken = after[j]
    if (oldToken !== undefined && oldToken === newToken) {
      push('unchanged', oldToken)
      i += 1
      j += 1
    } else if (
      oldToken !== undefined &&
      (newToken === undefined || lengthAt(i + 1, j) >= lengthAt(i, j + 1))
    ) {
      push('deleted', oldToken)
      i += 1
    } else {
      push('added', itemAt(after, j))
      j += 1
    }
  }
  return operations
}

interface Change {
  deleted: string[]
  added: string[]
  bridged: boolean
}
type Part = { kind: 'unchanged'; tokens: string[] } | ({ kind: 'change' } & Change)

function groupChanges(operations: Operation[]): Part[] {
  // Neighbouring deletions and additions form one change: deleted text first.
  const parts: Part[] = []
  for (const operation of operations) {
    const last = parts[parts.length - 1]
    if (operation.kind === 'unchanged') {
      parts.push({ kind: 'unchanged', tokens: [...operation.tokens] })
    } else if (last?.kind === 'change') {
      last[operation.kind].push(...operation.tokens)
    } else {
      parts.push({
        kind: 'change',
        deleted: operation.kind === 'deleted' ? [...operation.tokens] : [],
        added: operation.kind === 'added' ? [...operation.tokens] : [],
        bridged: false,
      })
    }
  }
  return parts
}

function bridgeShortPassages(parts: Part[]): Part[] {
  // A few unchanged words squeezed between edits read better as part of the
  // reworded phrase, unless they cross a sentence or paragraph boundary.
  const result: Part[] = []
  for (let index = 0; index < parts.length; index += 1) {
    const part = itemAt(parts, index)
    const previous = result[result.length - 1]
    const next = parts[index + 1]
    if (
      part.kind === 'unchanged' &&
      previous?.kind === 'change' &&
      next?.kind === 'change' &&
      part.tokens.filter(isWord).length <= BRIDGE_WORDS &&
      !part.tokens.some(isBreak)
    ) {
      previous.deleted.push(...part.tokens, ...next.deleted)
      previous.added.push(...part.tokens, ...next.added)
      previous.bridged = true
      index += 1
    } else {
      result.push(part)
    }
  }
  return result
}

function includeLeadingWord(parts: Part[]): void {
  // A reworded phrase starts with the word it rewords around, so the phrase
  // reads as a whole ("business or …" → "business processes and …").
  parts.forEach((part, index) => {
    const previous = parts[index - 1]
    if (part.kind !== 'change' || !part.bridged || previous?.kind !== 'unchanged') return
    const tokens = previous.tokens
    const length = tokens.length
    const space = tokens[length - 1]
    const word = tokens[length - 2]
    if (
      space !== undefined &&
      word !== undefined &&
      isSpace(space) &&
      !space.includes('\n') &&
      isWord(word)
    ) {
      tokens.splice(length - 2, 2)
      part.deleted.unshift(word, space)
      part.added.unshift(word, space)
    }
  })
}

function trimSharedWhitespace(segments: TextDiffSegment[]): TextDiffSegment[] {
  // Whitespace both versions share stays unchanged so spacing never looks edited.
  const result: TextDiffSegment[] = []
  const push = (segment: TextDiffSegment) => {
    if (!segment.text) return
    const last = result[result.length - 1]
    if (last?.kind === segment.kind) last.text += segment.text
    else result.push({ ...segment })
  }
  for (let index = 0; index < segments.length; index += 1) {
    const segment = itemAt(segments, index)
    const next = segments[index + 1]
    if (segment.kind === 'deleted' && next?.kind === 'added') {
      const lead = Math.min(leading(segment.text), leading(next.text))
      const trail = Math.min(trailing(segment.text), trailing(next.text))
      const sharedLead = segment.text.slice(0, lead) === next.text.slice(0, lead) ? lead : 0
      const sharedTrail =
        trail > 0 && segment.text.slice(-trail) === next.text.slice(-trail) ? trail : 0
      push({ kind: 'unchanged', text: segment.text.slice(0, sharedLead) })
      push({
        kind: 'deleted',
        text: segment.text.slice(sharedLead, segment.text.length - sharedTrail),
      })
      push({ kind: 'added', text: next.text.slice(sharedLead, next.text.length - sharedTrail) })
      push({ kind: 'unchanged', text: segment.text.slice(segment.text.length - sharedTrail) })
      index += 1
    } else {
      push(segment)
    }
  }
  return result
}
const leading = (text: string) => text.length - text.trimStart().length
const trailing = (text: string) => text.length - text.trimEnd().length

/** Compare two revision texts word by word for an inline, readable diff. */
export function diffRevisionText(before: string, after: string): TextDiffSegment[] {
  const parts = bridgeShortPassages(
    groupChanges(longestCommonSubsequence(tokenize(before), tokenize(after))),
  )
  includeLeadingWord(parts)
  const segments: TextDiffSegment[] = []
  for (const part of parts) {
    if (part.kind === 'unchanged') {
      segments.push({ kind: 'unchanged', text: part.tokens.join('') })
    } else {
      segments.push({ kind: 'deleted', text: part.deleted.join('') })
      segments.push({ kind: 'added', text: part.added.join('') })
    }
  }
  return trimSharedWhitespace(segments)
}

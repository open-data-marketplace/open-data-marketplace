import { describe, expect, it } from 'vitest'
import { truncateWords } from './truncateWords'

describe('truncateWords', () => {
  it('keeps descriptions at or below the word limit unchanged', () => {
    expect(truncateWords('One two three', 3)).toBe('One two three')
    expect(truncateWords('One two', 3)).toBe('One two')
    const exactlyAtLimit = Array.from({ length: 32 }, (_, index) => `word${index}`).join(' ')
    expect(truncateWords(exactlyAtLimit)).toBe(exactlyAtLimit)
    expect(truncateWords(`${exactlyAtLimit} overflow`)).toBe(`${exactlyAtLimit}…`)
  })

  it('truncates only at a word boundary and adds an ellipsis', () => {
    expect(truncateWords('A longer business description', 2)).toBe('A longer…')
  })

  it('returns an empty string for a missing or blank description', () => {
    expect(truncateWords(null)).toBe('')
    expect(truncateWords('   ')).toBe('')
  })

  it('removes unsupported markup before truncating', () => {
    expect(truncateWords('<strong>Trusted</strong> customer data', 2)).toBe('Trusted customer…')
  })
})

export const DEFAULT_DESCRIPTION_WORD_LIMIT = 32

export function truncateWords(
  value: string | null | undefined,
  maximumWords = DEFAULT_DESCRIPTION_WORD_LIMIT,
): string {
  const words = (value ?? '')
    .replace(/<[^>]*>/g, ' ')
    .trim()
    .split(/\s+/)
    .filter(Boolean)
  const wordLimit = Math.max(0, Math.floor(maximumWords))
  if (words.length <= wordLimit) return words.join(' ')
  if (wordLimit === 0) return '…'
  return `${words.slice(0, wordLimit).join(' ')}…`
}

export const REVIEW_SCORE_STATES = [
  { tone: 'danger', label: 'Needs improvement' },
  { tone: 'warning', label: 'Developing' },
  { tone: 'success', label: 'Strong' },
] as const

export function reviewScorePresentation(score: number | null | undefined) {
  if (score === null || score === undefined || !Number.isFinite(score)) return null
  const state = REVIEW_SCORE_STATES[score < 4 ? 0 : score < 7 ? 1 : 2]
  const percentage = Math.min(100, Math.max(0, score * 10))
  return { ...state, display: score.toFixed(1), percentage, value: percentage / 10 }
}

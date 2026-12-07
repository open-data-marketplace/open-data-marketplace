import { request } from './auth'
import type { ProductReviewPage } from './generated/product_review_page'
import type { ProductReviewSummary } from './generated/product_review_summary'

export const REVIEW_HISTORY_PAGE_SIZE = 10
export const REVIEW_DIMENSIONS = [
  { id: 'business_context', label: 'Business context' },
  { id: 'data_quality', label: 'Data quality' },
  { id: 'logical_model_business_layer', label: 'Logical model & business layer' },
  { id: 'lineage', label: 'Lineage' },
  { id: 'physical_asset_structure', label: 'Physical asset structure' },
] as const
export const REVIEW_DIMENSION_COUNT = REVIEW_DIMENSIONS.length

export function getDataProductReviews(
  productId: number,
  options: {
    summaryOnly?: boolean
    reviewId?: number
    submittedRevision?: string
    publishedVersion?: string
    offset?: number
    signal?: AbortSignal
  } = {},
): Promise<ProductReviewPage> {
  // The sidebar requests only summary fields; the overview loads one explanation at a time.
  const params = new URLSearchParams({ limit: String(REVIEW_HISTORY_PAGE_SIZE) })
  if (options.summaryOnly) params.set('summary_only', 'true')
  if (options.reviewId !== undefined) params.set('review_id', String(options.reviewId))
  if (options.submittedRevision) params.set('submitted_revision', options.submittedRevision)
  if (options.publishedVersion) params.set('published_version', options.publishedVersion)
  if (options.offset) params.set('offset', String(options.offset))
  return request(
    `/data-products/${productId}/reviews?${params}`,
    'GET',
    undefined,
    undefined,
    options.signal,
  )
}

export function formatReviewDate(value: string, withTime = false): string {
  // Review timestamps are persisted in UTC; retain the timezone when rendering older rows.
  const date = new Date(/Z$|[+-]\d{2}:\d{2}$/.test(value) ? value : `${value}Z`)
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    ...(withTime ? { timeStyle: 'medium' } : {}),
  }).format(date)
}

export function reviewStatus(review: ProductReviewSummary): string {
  // Only a completed five-dimension review has an overall score.
  if (review.status === 'completed') return review.provisional ? 'Provisional' : 'Completed'
  if (review.status === 'failed') return 'Review failed'
  if (review.status === 'queued') return 'Review queued'
  return `${review.dimensions_completed} of ${REVIEW_DIMENSION_COUNT} dimensions assessed`
}

export function retryDataProductReview(productId: number, reviewId: number, signal: AbortSignal) {
  // The server arbitrates retries for the exact failed revision.
  return request<void>(
    `/data-products/${productId}/reviews/${reviewId}/retry`,
    'POST',
    undefined,
    undefined,
    signal,
  )
}

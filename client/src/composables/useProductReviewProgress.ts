import { inject, provide, shallowRef, type InjectionKey, type ShallowRef } from 'vue'
import type { DataProduct } from '../services/dataProducts'
import type { ReleaseResponse } from '../services/generated/release_response'

type ReviewSubmission = { productId: number } & (
  | { submittedRevision: string; publishedVersion?: never }
  | { publishedVersion: string; submittedRevision?: never }
)
const submissionKey: InjectionKey<ShallowRef<ReviewSubmission | null>> = Symbol(
  'Product review submission',
)

export function provideProductReviewProgress() {
  // The Marketplace shell survives hash navigation and scopes submissions to the current session.
  const submission = shallowRef<ReviewSubmission | null>(null)
  provide(submissionKey, submission)
  return submission
}

export function useProductReviewProgress() {
  // Editors announce successful writes through the shell; only a matching queue record opens it.
  const submission = inject(submissionKey, null)
  return {
    trackProduct(product: DataProduct, previousRevision?: string) {
      if (
        submission &&
        product.last_updated !== previousRevision &&
        (product.status === 'design' ||
          product.status === 'build' ||
          product.status === 'published')
      ) {
        submission.value = { productId: product.id, submittedRevision: product.last_updated }
      }
    },
    trackRelease(release: ReleaseResponse) {
      if (submission && release) {
        submission.value = { productId: release.data_product_id, publishedVersion: release.version }
      }
    },
  }
}

export function useTrackedProductReview() {
  // Header rendering keeps polling independent of the page where the Product was submitted.
  return inject(submissionKey, null)
}

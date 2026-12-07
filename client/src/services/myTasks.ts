import { getMyReviewSummary } from './dataUseContracts'
import { summarizeMyOwnershipTasks } from './dataProducts'

export async function getMyTaskCount(): Promise<number> {
  // The navigation badge reflects both actionable queues, not just ownership acknowledgements.
  const [ownershipTasks, contractReviews] = await Promise.all([
    summarizeMyOwnershipTasks(),
    getMyReviewSummary(),
  ])
  const total = ownershipTasks.open + contractReviews.pending
  if (!Number.isSafeInteger(total) || total < 0)
    throw new Error('Your outstanding task count could not be calculated.')
  return total
}

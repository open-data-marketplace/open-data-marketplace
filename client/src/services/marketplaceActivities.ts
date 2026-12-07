import { request } from './auth'
import type { MarketplaceActivityFeed } from './generated/marketplace_activity_feed'
import type { MarketplaceRecentActivity } from './generated/marketplace_recent_activity'

export type { MarketplaceActivityFeedItem } from './generated/marketplace_activity_feed_item'
export type { MarketplaceActivityFeed } from './generated/marketplace_activity_feed'
export type { MarketplaceRecentActivity } from './generated/marketplace_recent_activity'

export const listRecentMarketplaceActivities = () =>
  request<MarketplaceRecentActivity[]>('/marketplace-activities/recent', 'GET')

export interface MarketplaceActivityFeedFilters {
  offset: number
  limit: number
  days: number | null
  eventType: MarketplaceActivityFeed['items'][number]['event_type'] | null
  search: string
}

export const listMarketplaceActivityFeed = (
  filters: MarketplaceActivityFeedFilters,
  signal?: AbortSignal,
) => {
  const query = new URLSearchParams({
    offset: String(filters.offset),
    limit: String(filters.limit),
    days: String(filters.days ?? 0),
  })
  if (filters.eventType) query.set('event_type', filters.eventType)
  if (filters.search) query.set('search', filters.search)

  return request<MarketplaceActivityFeed>(
    `/marketplace-activities/feed?${query.toString()}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

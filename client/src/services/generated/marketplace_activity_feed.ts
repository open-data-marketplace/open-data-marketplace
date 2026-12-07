import type { MarketplaceActivityFeedItem } from './marketplace_activity_feed_item'
import type { MarketplaceActivitySummary } from './marketplace_activity_summary'

export interface MarketplaceActivityFeed {
  items: MarketplaceActivityFeedItem[]
  total: number
  summary: MarketplaceActivitySummary
}

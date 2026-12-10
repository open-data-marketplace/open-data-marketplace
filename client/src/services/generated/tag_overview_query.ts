// OpenAPI query: /tags/overview
export interface TagOverviewQuery {
  search?: string
  sort?: "name" | "-name" | "asset_count" | "-asset_count"
  offset?: number
  limit?: number
}

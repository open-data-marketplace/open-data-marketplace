import type { PublishedSourceRule } from './published_source_rule'

export interface PublishedSourceRules {
  policy_id: number | null
  version: number | null
  rules: PublishedSourceRule[]
}

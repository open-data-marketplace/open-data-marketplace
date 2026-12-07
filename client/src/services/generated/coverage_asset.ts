import type { Attribution } from './attribution'

export interface CoverageAsset {
  id: number
  display_name: string
  covered: boolean
  attribution: Attribution
}

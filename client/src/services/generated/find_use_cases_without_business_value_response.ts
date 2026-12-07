import type { UseCaseValueItem } from './use_case_value_item'
import type { BusinessValueMetadata } from './business_value_metadata'

export interface FindUseCasesWithoutBusinessValueResponse {
  items: UseCaseValueItem[]
  metadata: BusinessValueMetadata
  limitations: string[]
}

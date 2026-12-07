import type { FindUseCasesWithoutBusinessValueResponse } from './find_use_cases_without_business_value_response'

export interface BusinessValueInsightsBlock {
  kind?: "business_value_insights"
  data: FindUseCasesWithoutBusinessValueResponse
}

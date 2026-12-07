import type { UserApplicationDomainResponsibilitySummary } from './user_application_domain_responsibility_summary'
import type { UserProfileDetail } from './user_profile_detail'
import type { PreviewCollection_UserResponsibilityDetail_ } from './preview_collection_user_responsibility_detail_'
import type { PreviewCollection_UserDataProductSummary_ } from './preview_collection_user_data_product_summary_'
import type { PreviewCollection_UserUseCaseSummary_ } from './preview_collection_user_use_case_summary_'
import type { PreviewCollection_UserDataAssetSummary_ } from './preview_collection_user_data_asset_summary_'
import type { PreviewCollection_UserGlossarySummary_ } from './preview_collection_user_glossary_summary_'
import type { PreviewCollection_UserBusinessTermSummary_ } from './preview_collection_user_business_term_summary_'
import type { PreviewCollection_UserSourceSystemSummary_ } from './preview_collection_user_source_system_summary_'

export interface UserDetailResponse {
  application_domain_responsibilities?: UserApplicationDomainResponsibilitySummary[]
  user: UserProfileDetail
  roles_and_responsibilities: PreviewCollection_UserResponsibilityDetail_
  data_products: PreviewCollection_UserDataProductSummary_
  use_cases: PreviewCollection_UserUseCaseSummary_
  data_assets: PreviewCollection_UserDataAssetSummary_
  glossaries: PreviewCollection_UserGlossarySummary_
  business_terms: PreviewCollection_UserBusinessTermSummary_
  source_systems: PreviewCollection_UserSourceSystemSummary_
}

import type { PublicationAssetReference } from './publication_asset_reference'

export interface PublicationMembershipChanges {
  claim?: PublicationAssetReference[]
  share?: PublicationAssetReference[]
  retain?: PublicationAssetReference[]
  unlink?: PublicationAssetReference[]
}

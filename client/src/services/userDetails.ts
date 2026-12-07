import { request } from './auth'
import type { UserDetailResponse } from './generated/user_detail_response'
import type { UserOwnedEntityPage } from './generated/user_owned_entity_page'

export type { UserDetailResponse } from './generated/user_detail_response'
export type { UserOwnedEntityPage } from './generated/user_owned_entity_page'

export const getUserDetails = (id: number) => request<UserDetailResponse>(`/users/${id}`, 'GET')

export function getUserOwnedEntities(
  id: number,
  collection: UserOwnedEntityPage['collection'],
  offset: number,
  limit: number,
) {
  const query = new URLSearchParams({
    collection,
    offset: String(offset),
    limit: String(limit),
  })
  return request<UserOwnedEntityPage>(`/users/${id}/owned-entities?${query}`, 'GET')
}

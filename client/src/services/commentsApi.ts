import { request } from './auth'
import type { CommentResponse } from './generated/comment_response'
import type { CommentPage } from './generated/comment_page'
import type { CommentCreate } from './generated/comment_create'
import type { CommentPatch } from './generated/comment_patch'
import type { CommentDeletion } from './generated/comment_deletion'

export type Comment = CommentResponse
export type EntityType = Comment['entity_type']
export type { CommentPage }
export const MAX_COMMENT_LENGTH = 5000

export function listComments(
  type: EntityType,
  id: number,
  offset = 0,
  signal?: AbortSignal,
): Promise<CommentPage> {
  // Fetch roots only; expanded child pages are requested separately.
  return request(
    `/comments/entities/${type}/${id}?offset=${offset}&limit=10`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
export function listReplies(id: number, offset = 0, signal?: AbortSignal): Promise<CommentPage> {
  // Keep conversations bounded until the reader asks for another child page.
  return request(
    `/comments/${id}/replies?offset=${offset}&limit=10`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
export function createComment(
  type: EntityType,
  id: number,
  body: string,
  parentId: number | null,
): Promise<Comment> {
  // The session determines the author; a reply supplies only its existing parent identity.
  const data: CommentCreate = { body, parent_id: parentId }
  return request(`/comments/entities/${type}/${id}`, 'POST', data)
}
export function editComment(comment: Comment, body: string): Promise<Comment> {
  // Never overwrite a saved version the author has not reviewed.
  const data: CommentPatch = { body }
  return request(`/comments/${comment.id}`, 'PATCH', data, {
    'If-Match': `"${comment.row_version}"`,
  })
}
export function deleteComment(comment: Comment, reason: string): Promise<Comment> {
  // Moderation returns a placeholder rather than removing the conversation identity.
  const data: CommentDeletion = { reason: reason.trim() || null }
  return request(`/comments/${comment.id}`, 'DELETE', data, {
    'If-Match': `"${comment.row_version}"`,
  })
}
export function getComment(id: number): Promise<Comment> {
  // Explicit conflict recovery reloads one saved comment without collapsing other threads.
  return request(`/comments/${id}`, 'GET')
}

export function validCommentBody(body: string): boolean {
  // Match the API's visible Unicode text rules while counting emoji as characters, not UTF-16 units.
  const characters = Array.from(body)
  return (
    characters.length <= MAX_COMMENT_LENGTH &&
    !characters.some((char) => /\p{Cc}/u.test(char) && !'\n\r\t'.includes(char)) &&
    /[^\p{White_Space}\p{Cf}\p{Cc}\p{Mn}\p{Me}]/u.test(body)
  )
}

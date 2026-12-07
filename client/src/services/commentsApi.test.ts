import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Comment } from './commentsApi'
const api = await vi.importActual<typeof import('./commentsApi')>('./commentsApi')
afterEach(() => vi.unstubAllGlobals())

describe('Comments API contract', () => {
  it('requests bounded root and child pages', async () => {
    const fetch = vi
      .fn()
      .mockImplementation(async () => new Response(JSON.stringify({ items: [] })))
    vi.stubGlobal('fetch', fetch)
    await api.listComments('data_asset', 8, 10)
    await api.listReplies(5, 20)
    expect(fetch.mock.calls.map((call) => call[0])).toEqual([
      '/api/comments/entities/data_asset/8?offset=10&limit=10',
      '/api/comments/5/replies?offset=20&limit=10',
    ])
  })
  it('sends session-attributed bodies with CSRF and reviewed edit/delete versions', async () => {
    const fetch = vi.fn().mockImplementation(async () => new Response(JSON.stringify({ id: 5 })))
    vi.stubGlobal('fetch', fetch)
    await api.createComment('use_case', 8, 'A question', 2)
    await api.editComment({ id: 5, row_version: 3 } as Comment, 'An edit')
    await api.deleteComment({ id: 5, row_version: 4 } as Comment, 'spam')
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ body: 'A question', parent_id: 2 })
    expect(fetch.mock.calls[1][1].headers).toMatchObject({
      'If-Match': '"3"',
      'X-Marketplace-CSRF': '1',
    })
    expect(fetch.mock.calls[2][1].headers).toMatchObject({ 'If-Match': '"4"' })
  })
  it('preserves concurrency failures for inline draft recovery', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          new Response(JSON.stringify({ detail: 'Changed by another session' }), { status: 409 }),
        ),
    )
    await expect(
      api.editComment({ id: 5, row_version: 1 } as Comment, 'Edit'),
    ).rejects.toMatchObject({ status: 409, message: 'Changed by another session' })
  })
})

it('validates visible text and Unicode character limits consistently with the API', () => {
  // Formatting-only and control-containing drafts are invalid before making a network request.
  expect(api.validCommentBody(' \n\t')).toBe(false)
  expect(api.validCommentBody('\u200b')).toBe(false)
  expect(api.validCommentBody('bad\u0000')).toBe(false)
  expect(api.validCommentBody('Helpful\nquestion')).toBe(true)
  expect(api.validCommentBody('🌍'.repeat(5000))).toBe(true)
  expect(api.validCommentBody('🌍'.repeat(5001))).toBe(false)
})

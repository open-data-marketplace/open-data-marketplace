import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { apiFetch } from './auth'
import { getIssue, getIssues } from './dataIssues'
import { findSimilarDataIssues, searchDataIssueCandidates } from './dataIssueFinder'
import type { IssueDetail } from './generated/issue_detail'
import type { IssueListItem } from './generated/issue_list_item'

vi.mock('./auth', async (original) => ({ ...(await original<object>()), apiFetch: vi.fn() }))
vi.mock('./dataIssues', () => ({ getIssue: vi.fn(), getIssues: vi.fn() }))
beforeEach(() => vi.clearAllMocks())
afterEach(() => vi.restoreAllMocks())
const result = {
  mode: 'existing_issue',
  items: [],
  returned_count: 0,
  summary: 'No matches.',
  query_summary: 'Current issue',
  warnings: [],
  truncated: false,
}
function reply(id: number, value: object, stream = false) {
  // Cover both transport formats accepted by the deployed MCP server.
  const body = JSON.stringify({ jsonrpc: '2.0', id, result: value })
  return new Response(stream ? `event: message\ndata: ${body}\n\n` : body, {
    headers: {
      'Content-Type': stream ? 'text/event-stream' : 'application/json',
      'Mcp-Session-Id': 'test-session',
    },
  })
}
function transport(value: object, stream = false) {
  // A search owns a handshake, initialization notification, call and session cleanup.
  vi.mocked(apiFetch)
    .mockResolvedValueOnce(reply(1, { protocolVersion: '2024-11-05' }))
    .mockResolvedValueOnce(new Response(null, { status: 202 }))
    .mockResolvedValueOnce(reply(2, value, stream))
    .mockResolvedValue(new Response(null, { status: 204 }))
}
describe('Data Issue finder MCP transport', () => {
  it.each([false, true])(
    'calls the advertised tool with the human session (SSE=%s)',
    async (stream) => {
      transport({ structuredContent: result }, stream)
      expect(
        await findSimilarDataIssues({ issue_id: 7, category: 'QUALITY', include_closed: true }),
      ).toEqual(result)
      const call = vi.mocked(apiFetch).mock.calls[2]
      expect(call[0]).toBe('/mcp/')
      expect(JSON.parse(call[1].body as string)).toMatchObject({
        method: 'tools/call',
        params: {
          name: 'data_issue_find_similar',
          arguments: { input: { issue_id: 7, category: 'QUALITY', include_closed: true } },
        },
      })
      expect(call[1].headers).toMatchObject({ 'Mcp-Session-Id': 'test-session' })
      expect(apiFetch).toHaveBeenLastCalledWith(
        '/mcp/',
        expect.objectContaining({ method: 'DELETE' }),
      )
    },
  )
  it('preserves a semantic index error instead of treating it as no matches', async () => {
    transport({
      isError: true,
      content: [
        {
          type: 'text',
          text: JSON.stringify({
            code: 'unavailable',
            message: 'Semantic index is unavailable.',
            retryable: true,
          }),
        },
      ],
    })
    await expect(findSimilarDataIssues({ issue_id: 7 })).rejects.toThrow(
      'Semantic index is unavailable.',
    )
    expect(apiFetch).toHaveBeenLastCalledWith(
      '/mcp/',
      expect.objectContaining({ method: 'DELETE' }),
    )
  })
  it('releases the session when an in-flight call is cancelled', async () => {
    const abort = new AbortController()
    vi.mocked(apiFetch)
      .mockResolvedValueOnce(reply(1, {}))
      .mockResolvedValueOnce(new Response(null, { status: 202 }))
      .mockRejectedValueOnce(new DOMException('Cancelled', 'AbortError'))
      .mockResolvedValue(new Response(null, { status: 204 }))
    await expect(findSimilarDataIssues({ issue_id: 7 }, abort.signal)).rejects.toMatchObject({
      name: 'AbortError',
    })
    expect(apiFetch).toHaveBeenLastCalledWith(
      '/mcp/',
      expect.objectContaining({ method: 'DELETE' }),
    )
  })
})
describe('Data Issue name and description search', () => {
  it('finds description-only matches, excludes the current issue and exposes remaining pages', async () => {
    vi.mocked(getIssues).mockResolvedValue({
      items: [{ id: 7 }, { id: 8 }, { id: 9 }] as IssueListItem[],
      total: 28,
      offset: 0,
      limit: 20,
    })
    vi.mocked(getIssue).mockImplementation(
      async (id) =>
        ({
          id,
          title: 'Unrelated title',
          description: id === 8 ? 'Null customer identifier after refresh' : 'Healthy records',
          primary_subject: null,
        }) as IssueDetail,
    )
    const page = await searchDataIssueCandidates(7, 'CUSTOMER IDENTIFIER', false, 0)
    expect(page.items.map((item) => item.id)).toEqual([8])
    expect(page.nextOffset).toBe(3)
    expect(getIssue).not.toHaveBeenCalledWith(7, undefined)
    expect(getIssues).toHaveBeenCalledWith(
      expect.objectContaining({ categories: ['QUALITY'], scope: 'open', limit: 20 }),
    )
  })
  it('fails closed when a detail is no longer authorized', async () => {
    vi.mocked(getIssues).mockResolvedValue({
      items: [{ id: 8 }] as IssueListItem[],
      total: 1,
      offset: 0,
      limit: 20,
    })
    vi.mocked(getIssue).mockRejectedValue(new Error('Not found or forbidden'))
    await expect(searchDataIssueCandidates(7, '', true, 0)).rejects.toThrow(
      'Not found or forbidden',
    )
  })
})

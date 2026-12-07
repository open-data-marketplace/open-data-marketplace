import { expect, it, vi } from 'vitest'
import { getMcpLog } from './mcpLog'
import { request } from './auth'

vi.mock('./auth', () => ({ request: vi.fn() }))
it('encodes literal actor attributes and forwards cancellation to the bounded read API', () => {
  // Emails and agent labels must remain query values, including plus signs and SQL wildcard text.
  const controller = new AbortController()
  void getMcpLog(
    {
      offset: 100,
      limit: 100,
      outcome: 'denied',
      caller_kind: 'agent',
      actor_search: 'agent+catalogue_%@example.test',
      tool_search: 'get_data_product',
    },
    controller.signal,
  )
  const [path, method, , , signal] = vi.mocked(request).mock.calls[0]
  const params = new URL(path, 'http://localhost').searchParams
  expect(params.get('actor_search')).toBe('agent+catalogue_%@example.test')
  expect(params.get('offset')).toBe('100')
  expect(params.get('outcome')).toBe('denied')
  expect(params.get('caller_kind')).toBe('agent')
  expect(params.get('tool_search')).toBe('get_data_product')
  expect(method).toBe('GET')
  expect(signal).toBe(controller.signal)
})

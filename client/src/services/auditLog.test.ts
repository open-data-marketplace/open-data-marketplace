import { expect, it, vi } from 'vitest'
import { getAuditLog } from './auditLog'
import { request } from './auth'

vi.mock('./auth', () => ({ request: vi.fn() }))
it('encodes literal actor attributes and forwards cancellation to the bounded read API', () => {
  // Emails and agent labels must remain query values, including plus signs and SQL wildcard text.
  const controller = new AbortController()
  void getAuditLog(
    {
      offset: 100,
      limit: 100,
      operation: 'update',
      actor_kind: 'agent',
      actor_search: 'agent+catalogue_%@example.test',
    },
    controller.signal,
  )
  const [path, method, , , signal] = vi.mocked(request).mock.calls[0]
  const params = new URL(path, 'http://localhost').searchParams
  expect(params.get('actor_search')).toBe('agent+catalogue_%@example.test')
  expect(params.get('offset')).toBe('100')
  expect(params.get('operation')).toBe('update')
  expect(params.get('actor_kind')).toBe('agent')
  expect(method).toBe('GET')
  expect(signal).toBe(controller.signal)
})

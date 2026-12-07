import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  login,
  logout,
  onAuthenticationRequired,
  onResourceNotFound,
  request,
} from './auth'
import { streamAgentMessage } from './agentChat'
import { validateTaxonomyImport } from './taxonomyImports'
const unsubscribers: Array<() => void> = []
afterEach(() => {
  // Recovery listeners belong to their mounted application or test lifetime.
  unsubscribers.splice(0).forEach((stop) => stop())
  vi.unstubAllGlobals()
})
function observeSession() {
  // Observe recovery independently of whichever feature made the failed request.
  const listener = vi.fn()
  unsubscribers.push(onAuthenticationRequired(listener))
  return listener
}
describe('session-aware API transport', () => {
  it.each([404, 401, 403, 500])(
    'announces a watched primary missing read only for status %s',
    async (status) => {
      const missing = vi.fn()
      unsubscribers.push(onResourceNotFound(['/assets/5'], missing))
      vi.stubGlobal(
        'fetch',
        vi.fn(async () => Response.json({ detail: 'Controlled error' }, { status })),
      )
      await expect(request('/assets/5?include_relationships=false', 'GET')).rejects.toMatchObject({
        status,
      })
      expect(missing).toHaveBeenCalledTimes(status === 404 ? 1 : 0)
      missing.mockClear()
      await expect(request('/assets/5/relationships', 'GET')).rejects.toMatchObject({ status })
      await expect(request('/assets/5', 'DELETE')).rejects.toMatchObject({ status })
      expect(missing).not.toHaveBeenCalled()
    },
  )

  it('does not deliver a stale missing read to a replacement page watching the same entity', async () => {
    // Navigating away and back must not inherit a previous request's missing-entity response.
    let finish!: (value: Response) => void
    vi.stubGlobal(
      'fetch',
      vi.fn(
        () =>
          new Promise<Response>((resolve) => {
            finish = resolve
          }),
      ),
    )
    const oldMissing = vi.fn()
    const stop = onResourceNotFound(['/assets/5'], oldMissing)
    const pending = request('/assets/5', 'GET').catch((caught: unknown) => caught)
    stop()
    const newMissing = vi.fn()
    unsubscribers.push(onResourceNotFound(['/assets/5'], newMissing))
    finish(Response.json({ detail: 'Missing' }, { status: 404 }))
    expect(await pending).toBeInstanceOf(ApiError)
    expect(oldMissing).not.toHaveBeenCalled()
    expect(newMissing).not.toHaveBeenCalled()
  })

  it.each([
    ['Rejected', 'Rejected'],
    [
      { code: 'PRODUCT_STATUS_TRANSITION', message: 'Published history cannot be downgraded' },
      'Published history cannot be downgraded',
    ],
    [{ message: 7 }, 'Something went wrong. Please try again.'],
  ])('preserves domain error details and exposes their message', async (detail, message) => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ detail }, { status: 409 })),
    )
    await expect(request('/data-products/1', 'PUT', {})).rejects.toMatchObject({
      message,
      status: 409,
      detail,
    })
  })

  it.each([
    [
      [
        {
          loc: ['body', 'password'],
          msg: 'Value error, Use 12 to 128 characters with uppercase, lowercase, a digit and a symbol.',
          type: 'value_error',
          input: 'private-submitted-value',
        },
      ],
      'Use 12 to 128 characters with uppercase, lowercase, a digit and a symbol.',
    ],
    [
      [
        { loc: ['body', 'firstname'], msg: 'String should have at least 1 character' },
        { loc: ['body', 'password'], msg: 'String should have at least 12 characters' },
      ],
      'String should have at least 1 character String should have at least 12 characters',
    ],
    [[{ loc: ['body'], msg: 'Value error, Passwords do not match' }], 'Passwords do not match'],
    [[null, 7, {}, { msg: 7 }, { msg: ' ' }, { msg: 'Invalid field' }], 'Invalid field'],
    [[], 'Something went wrong. Please try again.'],
    [[null, { msg: 7 }], 'Something went wrong. Please try again.'],
  ])('surfaces validation messages without submitted values', async (detail, message) => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ detail }, { status: 422 })),
    )
    await expect(request('/auth/register', 'POST', {})).rejects.toMatchObject({
      message,
      status: 422,
      detail,
    })
  })

  it('keeps the generic error for non-JSON server failures', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('<html>Unavailable</html>', { status: 502 })),
    )
    await expect(request('/auth/register', 'POST', {})).rejects.toMatchObject({
      message: 'Something went wrong. Please try again.',
      status: 502,
    })
  })

  it.each([401, 403, 500])(
    'announces only authentication failures for status %s',
    async (status) => {
      const listener = observeSession()
      vi.stubGlobal(
        'fetch',
        vi.fn(async () => Response.json({ detail: 'Rejected' }, { status })),
      )
      await expect(request('/protected', 'GET')).rejects.toBeInstanceOf(ApiError)
      expect(listener).toHaveBeenCalledTimes(status === 401 ? 1 : 0)
    },
  )
  it('does not expire the session on a network failure', async () => {
    // Connectivity problems do not prove that the session cookie is invalid.
    const listener = observeSession()
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('Failed to fetch')
      }),
    )
    await expect(request('/protected', 'GET')).rejects.toThrow('Failed to fetch')
    expect(listener).not.toHaveBeenCalled()
  })
  it.each(['/auth/login', '/auth/register', '/auth/logout'])(
    'does not announce rejected credentials or logout at %s',
    async (path) => {
      const listener = observeSession()
      vi.stubGlobal(
        'fetch',
        vi.fn(async () => Response.json({ detail: 'Rejected' }, { status: 401 })),
      )
      await expect(request(path, 'POST')).rejects.toBeInstanceOf(ApiError)
      expect(listener).not.toHaveBeenCalled()
    },
  )
  it('unsubscribes recovery when its application leaves', async () => {
    // An old mounted application's state must not receive future failures.
    const listener = vi.fn()
    const stop = onAuthenticationRequired(listener)
    stop()
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(null, { status: 401 })),
    )
    await expect(request('/protected', 'GET')).rejects.toBeInstanceOf(ApiError)
    expect(listener).not.toHaveBeenCalled()
  })
  it.each(['login', 'logout'])(
    'ignores stale 401 notifications after successful %s',
    async (action) => {
      // Concurrent old requests must not invalidate a newly established session.
      const listener = observeSession()
      let finish!: (value: Response) => void
      vi.stubGlobal(
        'fetch',
        vi.fn(async (input: RequestInfo | URL) => {
          if (String(input) === '/api/protected')
            return new Promise<Response>((resolve) => {
              finish = resolve
            })
          return action === 'logout'
            ? new Response(null, { status: 204 })
            : Response.json({ id: 1 })
        }),
      )
      const oldRequest = request('/protected', 'GET').catch((caught: unknown) => caught)
      if (action === 'login') await login({ username: 'alice', password: 'secret' })
      else await logout()
      finish(new Response(null, { status: 401 }))
      expect(await oldRequest).toBeInstanceOf(ApiError)
      expect(listener).not.toHaveBeenCalled()
    },
  )
  it('announces unauthorized streaming and multipart requests', async () => {
    // Chat and taxonomy uploads need the same recovery path as ordinary JSON endpoints.
    const listener = observeSession()
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ detail: 'Not authenticated' }, { status: 401 })),
    )
    await expect(
      streamAgentMessage(
        'chat',
        { message: 'Hello', request_id: 'request-1' },
        () => undefined,
        new AbortController().signal,
      ),
    ).rejects.toBeInstanceOf(ApiError)
    await expect(validateTaxonomyImport(1, new File(['data'], 'terms.ttl'), {})).rejects.toThrow()
    expect(listener).toHaveBeenCalledTimes(2)
  })
})

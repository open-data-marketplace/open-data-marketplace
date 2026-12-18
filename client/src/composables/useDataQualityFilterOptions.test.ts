import { effectScope } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { setAnonymousVisitor } from '../services/accessState'
import { useDataQualityFilterOptions } from './useDataQualityFilterOptions'

afterEach(() => {
  // Each inventory starts with its own visitor and transport.
  setAnonymousVisitor(false)
  vi.unstubAllGlobals()
})

function inventory(
  load: (offset: number) => Promise<Response>,
  domains?: (offset: number, signal?: AbortSignal | null) => Promise<Response>,
) {
  // Exercise the HTTP projections, including their cancellation signals.
  const scope = effectScope()
  const calls: { path: string; offset: number; signal?: AbortSignal | null }[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const { pathname, searchParams } = new URL(url, location.href)
      if (pathname.endsWith('/domains'))
        return domains?.(Number(searchParams.get('offset')), init?.signal) ?? Response.json([])
      if (pathname.endsWith('/asset-types')) return Response.json({ items: [] })
      const offset = Number(searchParams.get('offset'))
      calls.push({ path: pathname, offset, signal: init?.signal })
      return load(offset)
    }),
  )
  return { ...scope.run(useDataQualityFilterOptions)!, calls, scope }
}

function page(total: number, offset = 0) {
  // The final source page may be empty or shorter than the page size.
  return Response.json({
    total,
    items: Array.from({ length: Math.min(100, total - offset) }, (_, i) => ({
      id: i + offset + 1,
      name: 'Warehouse',
    })),
  })
}

it.each(['unmount', 'retry'])(
  'stops Domain pagination after %s even if the old transport completes',
  async (mode) => {
    // A full first page would normally trigger a second read at offset 100.
    let finish!: (response: Response) => void
    const domains = vi
      .fn(async () => Response.json([{ id: 7, name: 'Current' }]))
      .mockReturnValueOnce(
        new Promise<Response>((resolve) => {
          finish = resolve
        }),
      )
    const view = inventory(async () => page(0), domains)
    const pending = view.loadOptions()
    await flushPromises()
    if (mode === 'retry') await view.loadOptions()
    else view.scope.stop()
    finish(Response.json(Array.from({ length: 100 }, (_, id) => ({ id, name: 'Old' }))))
    await pending
    expect(domains).toHaveBeenCalledTimes(mode === 'retry' ? 2 : 1)
    expect(view.domains.value.map((row) => row.name)).toEqual(mode === 'retry' ? ['Current'] : [])
    expect(view.optionsError.value).toBe('')
    view.scope.stop()
  },
)

it.each([0, 100, 101])('publishes the complete public list of %i systems', async (total) => {
  setAnonymousVisitor(true)
  const view = inventory(async (offset) => page(total, offset))
  await view.loadOptions()
  expect(view.sourceSystems.value).toHaveLength(total)
  expect(view.calls.map((call) => call.offset)).toEqual(total > 100 ? [0, 100] : [0])
  expect(view.calls[0].path).toContain('/application-domain-explorer/sources')
  expect(view.calls[0].signal?.aborted).toBe(false)
  view.scope.stop()
})

it.each([0, 100])('stops authenticated enumeration after leaving at offset %i', async (pending) => {
  // A late successful response must not start another page even if fetch ignores cancellation.
  let finish!: (response: Response) => void
  const view = inventory(async (offset) =>
    offset === pending
      ? new Promise<Response>((resolve) => {
          finish = resolve
        })
      : page(601, offset),
  )
  const work = view.loadOptions()
  await flushPromises()
  view.scope.stop()
  expect(view.calls[view.calls.length - 1]?.path).toContain('/source-systems')
  expect(view.calls[view.calls.length - 1]?.signal?.aborted).toBe(true)
  finish(page(601, pending))
  await work
  expect(view.calls.map((call) => call.offset)).toEqual(pending ? [0, 100, 200, 300, 400] : [0])
  expect(view.sourceSystems.value).toEqual([])
})

it.each([true, false])('ignores a superseded first page (failure = %s)', async (failed) => {
  let finish!: (response: Response) => void
  let request = 0
  const view = inventory(async () =>
    request++ > 0
      ? page(1)
      : new Promise<Response>((resolve) => {
          finish = resolve
        }),
  )
  const stale = view.loadOptions()
  await flushPromises()
  await view.loadOptions()
  expect(view.calls[0].signal?.aborted).toBe(true)
  finish(failed ? new Response(null, { status: 500 }) : page(201))
  await stale
  expect(view.calls).toHaveLength(2)
  expect(view.sourceSystems.value).toHaveLength(1)
  expect(view.optionsError.value).toBe('')
  view.scope.stop()
})

it('retries a failed second page without publishing partial choices', async () => {
  let failed = true
  const view = inventory(async (offset) =>
    offset && failed ? new Response(null, { status: 500 }) : page(101, offset),
  )
  await view.loadOptions()
  expect(view.optionsError.value).toBeTruthy()
  expect(view.sourceSystems.value).toEqual([])
  failed = false
  await view.loadOptions()
  expect(view.sourceSystems.value).toHaveLength(101)
  expect(view.optionsError.value).toBe('')
  view.scope.stop()
})

it.each([true, false])(
  'bounds page requests and retains source order (public = %s)',
  async (isPublic) => {
    // A slow first page in the batch must not reorder choices or trigger unlimited reads.
    setAnonymousVisitor(isPublic)
    let release!: (response: Response) => void
    const view = inventory(async (offset) =>
      offset === 100
        ? new Promise<Response>((resolve) => {
            release = resolve
          })
        : page(501, offset),
    )
    const pending = view.loadOptions()
    await flushPromises()
    expect(view.calls.map(({ offset }) => offset)).toEqual([0, 100, 200, 300, 400])
    expect(view.sourceSystems.value).toEqual([])
    release(page(501, 100))
    await pending
    expect(view.sourceSystems.value.map((row) => row.id)).toEqual(
      Array.from({ length: 501 }, (_, i) => i + 1),
    )
    expect(view.calls.map(({ offset }) => offset)).toEqual([0, 100, 200, 300, 400, 500])
    view.scope.stop()
  },
)

it('cancels sibling source reads after a failed page and stops before the next batch', async () => {
  const view = inventory(async (offset) =>
    offset === 100 ? new Response(null, { status: 503 }) : page(601, offset),
  )
  await view.loadOptions()
  expect(view.optionsError.value).toBeTruthy()
  expect(view.sourceSystems.value).toEqual([])
  expect(view.calls.map(({ offset }) => offset)).toEqual([0, 100, 200, 300, 400])
  expect(view.calls.every((call) => call.signal?.aborted)).toBe(true)
  view.scope.stop()
})

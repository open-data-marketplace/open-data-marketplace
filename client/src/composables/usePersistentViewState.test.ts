import { mount } from '@vue/test-utils'
import { defineComponent, nextTick, ref } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  setViewAccount,
  parseViewField,
  serializeViewFields,
  usePersistentViewState,
  viewReturnRoute,
  rememberViewRoute,
} from './usePersistentViewState'

beforeEach(() => {
  setViewAccount(null)
  // Browsing contexts must not spill between visitors or unrelated test pages.
  sessionStorage.clear()
  window.history.replaceState(null, '', '#products')
})

describe('browsing URL codecs', () => {
  it('round-trips Unicode, spaces, ampersands and repeated filter identifiers', () => {
    // Labels are user text; filters remain stable identifiers and are never split on punctuation.
    const defaults = { q: '', domain: [], sort: 'name-asc', page: 1, enabled: false }
    const values = {
      q: '客户 & Customer café + north?',
      domain: ['17', '42'],
      sort: 'name-desc',
      page: 3,
      enabled: true,
    }
    const params = serializeViewFields(values, defaults)
    for (const [key, fallback] of Object.entries(defaults))
      expect(parseViewField(params, key, fallback)).toEqual(values[key as keyof typeof values])
    expect(params.getAll('domain')).toEqual(['17', '42'])
    expect(params.toString()).toContain('%26')
  })
  it.each(['0', '-2', 'NaN', 'Infinity', '1.3', '999999999999999999999'])(
    'rejects invalid page %s',
    (page) => {
      // Unsafe offsets must never become API requests.
      expect(parseViewField(new URLSearchParams({ page }), 'page', 1, { minimum: 1 })).toBe(1)
    },
  )
  it('validates scalar, boolean, array and nullable selectors', () => {
    // Unknown lifecycle values fall back instead of causing failed filtered requests.
    const params = new URLSearchParams(
      'sort=secret&enabled=maybe&owner=-1&domain=2&domain=2&domain=oops&domain=7&letter=W',
    )
    expect(parseViewField(params, 'sort', 'name-asc', { values: ['name-asc', 'name-desc'] })).toBe(
      'name-asc',
    )
    expect(parseViewField(params, 'enabled', false)).toBe(false)
    expect(parseViewField(params, 'owner', null)).toBeNull()
    expect(parseViewField(params, 'domain', [], { numericArray: true })).toEqual([2, 7])
    expect(parseViewField(params, 'domain', [], { pattern: /^[1-9]\d*$/ })).toEqual(['2', '7'])
    expect(parseViewField(params, 'letter', null, { nullableText: true, values: ['W'] })).toBe('W')
    expect(parseViewField(new URLSearchParams('offset=3'), 'offset', 0, { step: 20 })).toBe(0)
  })
  it('omits defaults while retaining unrelated route context', () => {
    // A control reset clears its own parameters without erasing a meaningful tab or workflow flag.
    const defaults = { q: '', domain: [], page: 1 }
    const params = serializeViewFields(
      defaults,
      defaults,
      new URLSearchParams('q=old&domain=2&page=3&tab=lineage'),
    )
    expect(params.toString()).toBe('tab=lineage')
  })
})

function pageState() {
  // This harness follows collection setup order: hydrate first, then install request/reset behaviour.
  const q = ref(''),
    domain = ref<string[]>([]),
    page = ref(1)
  const wrapper = mount(
    defineComponent({
      setup() {
        usePersistentViewState('products', { q, domain, page }, { page: { minimum: 1 } })
        return () => null
      },
    }),
  )
  return { wrapper, q, domain, page }
}

describe('view lifetime and return navigation', () => {
  it('keeps bare destinations private while explicit links and same-account return survive', () => {
    // Older unowned criteria and departing watchers must never populate the next account.
    sessionStorage.setItem('marketplace.view-return:products', 'q=legacy')
    expect(viewReturnRoute('products')).toBe('products')
    rememberViewRoute('products', 'q=public')
    setViewAccount(1)
    expect(viewReturnRoute('products')).toBe('products')
    window.history.replaceState(null, '', '#products?q=first')
    const first = pageState()
    setViewAccount(2)
    first.q.value = 'late'
    expect(viewReturnRoute('#products')).toBe('#products')
    rememberViewRoute('products', 'q=second')
    expect(viewReturnRoute('#products?q=link')).toBe('#products?q=link')
    setViewAccount(null)
    expect(viewReturnRoute('products')).toBe('products?q=public')
    setViewAccount(1)
    expect(viewReturnRoute('products')).toBe('products?q=first')
    first.wrapper.unmount()
  })

  it('drops only inherited browse fields on account changes and preserves explicit links', () => {
    // Cleanup must work without session storage or losing unrelated history metadata.
    setViewAccount(7)
    history.replaceState({ marketplacePosition: 4 }, '', '#products?context=keep')
    const page = pageState()
    page.q.value = 'private'
    page.domain.value = ['2', '7']
    setViewAccount(7)
    expect(location.hash).toContain('q=private')
    setViewAccount(null)
    expect(location.hash).toBe('#products?context=keep')
    expect(history.state).toEqual({ marketplacePosition: 4 })
    page.wrapper.unmount()
    history.replaceState(null, '', '#products?q=bookmark')
    setViewAccount(8)
    expect(location.hash).toBe('#products?q=bookmark')
  })

  it('opens Checks without remembered filters while retaining explicit filtered URLs', () => {
    sessionStorage.setItem(
      'marketplace.view-return:data-quality/checks',
      'q=Data+is+fresh&domain=7',
    )
    expect(viewReturnRoute('#data-quality/checks')).toBe('#data-quality/checks')
    expect(viewReturnRoute('data-quality/checks')).toBe('data-quality/checks')
    expect(viewReturnRoute('#data-quality/checks?q=Data+is+fresh&domain=7')).toBe(
      '#data-quality/checks?q=Data+is+fresh&domain=7',
    )
    rememberViewRoute('data-quality/checks', 'q=another&domain=2')
    expect(sessionStorage.getItem('marketplace.view-return:data-quality/checks')).toBeNull()
  })
  it('hydrates once and replaces a history entry without navigation events', async () => {
    // Typing should not add a Back stop for each letter or trigger dispatcher remounts.
    window.history.replaceState({ existing: true }, '', '#products?q=customer&domain=2&page=3')
    const length = history.length
    const state = pageState()
    expect(state.q.value).toBe('customer')
    expect(state.domain.value).toEqual(['2'])
    expect(state.page.value).toBe(3)
    state.q.value = 'new & query'
    await nextTick()
    expect(new URLSearchParams(location.hash.split('?')[1]).get('q')).toBe('new & query')
    expect(history.length).toBe(length)
    expect(history.state).toEqual({ existing: true })
    state.wrapper.unmount()
  })
  it('restores a bookmark/history destination after unmount without confusing routes', () => {
    // A detail excursion uses the exact results URL, while another catalogue has its own context.
    const first = pageState()
    first.q.value = 'Customer'
    first.domain.value = ['2', '7']
    first.page.value = 3
    const prior = location.hash
    first.wrapper.unmount()
    history.replaceState(null, '', '#products/22')
    expect(viewReturnRoute('#products')).toBe(prior)
    expect(viewReturnRoute('#users')).toBe('#users')
    history.replaceState(null, '', prior)
    const back = pageState()
    expect(back.q.value).toBe('Customer')
    expect(back.domain.value).toEqual(['2', '7'])
    expect(back.page.value).toBe(3)
    back.wrapper.unmount()
  })
  it('keeps explicit filtered URLs authoritative and clears remembered state on reset', () => {
    // Clearing results must not resurrect older filters through the breadcrumb.
    const state = pageState()
    state.q.value = 'Customer'
    expect(viewReturnRoute('products?q=explicit')).toBe('products?q=explicit')
    state.q.value = ''
    expect(location.hash).toBe('#products')
    expect(viewReturnRoute('products')).toBe('products')
    state.wrapper.unmount()
  })
  it('ignores a departing view and never caches unknown parameters', () => {
    // Authorization and form context are not part of the state allow-list.
    history.replaceState(null, '', '#products?workflow=keep')
    const state = pageState()
    state.q.value = 'hello'
    expect(viewReturnRoute('products')).toBe('products?q=hello')
    expect(location.hash).toContain('workflow=keep')
    history.replaceState(null, '', '#users')
    state.q.value = 'late callback'
    expect(location.hash).toBe('#users')
    state.wrapper.unmount()
  })
  it('still supports URL history when session storage is unavailable', () => {
    // Browser privacy restrictions must not turn a search into a navigation error.
    const spy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('denied')
    })
    expect(() => rememberViewRoute('products', 'q=test')).not.toThrow()
    spy.mockRestore()
  })
})

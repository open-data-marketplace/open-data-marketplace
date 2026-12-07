import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { dataProductPageFixture } from '../../testUtils'
import type { Domain } from '../../services/domains'
import type { DataQualityDomainOverviewItem } from '../../services/dataQuality'
import DomainSubdomainsPanel from './DomainSubdomainsPanel.vue'

const children: Domain[] = Array.from({ length: 8 }, (_, index) => ({
  id: 10 + index,
  name: `Operating area ${index + 1}`,
  description: 'Existing business scope',
  functional_owner_id: 1,
  parent_domain_id: 2,
  icon: 'flag',
}))

const qualityFixture: DataQualityDomainOverviewItem = {
  domain_id: 10,
  domain_name: children[0].name,
  description: children[0].description,
  icon: null,
  score: '78.6',
  rag_status: 'green',
  coverage: '80',
  asset_coverage: '77.42',
  total_assets: 31,
  assessed_assets: 24,
  unassessed_assets: 7,
  unknown_assessments: 0,
  total_active_checks: 31,
  passed_checks: 24,
  warned_checks: 0,
  failed_checks: 7,
  error_checks: 0,
  missing_checks: 0,
  assessed_at: null,
}

function mockCounts(
  failingPath = () => '',
  qualityOverride: Partial<DataQualityDomainOverviewItem> = {},
  useCasesTotal = 4,
) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost')
    if (url.pathname === failingPath())
      return new Response(JSON.stringify({ detail: 'Unavailable' }), { status: 503 })
    if (url.pathname === '/api/data-products/discovery') {
      const page = dataProductPageFixture([])
      return new Response(
        JSON.stringify({
          ...page,
          facets: {
            ...page.facets,
            domains: [
              { id: 10, name: children[0].name, count: 5 },
              { id: 11, name: children[1].name, count: 1 },
            ],
          },
        }),
      )
    }
    if (url.pathname === '/api/glossaries')
      return new Response(
        JSON.stringify([
          { id: 100, domain_id: 10 },
          { id: 101, domain_id: 10 },
          { id: 102, domain_id: 11 },
          { id: 999, domain_id: 999 },
        ]),
      )
    if (url.pathname === '/api/use-cases')
      return new Response(JSON.stringify({ items: [], total: useCasesTotal }))
    if (url.pathname === '/api/data-quality/domains/overview') {
      const domain =
        children.find((child) => child.name === url.searchParams.get('search')) ?? children[0]
      return new Response(
        JSON.stringify({
          items: [
            {
              ...qualityFixture,
              domain_id: domain.id,
              domain_name: domain.name,
              ...qualityOverride,
            },
          ],
          total: 1,
        }),
      )
    }
    const totals: Record<string, number> = {
      '/api/glossaries/100/terms': 6,
      '/api/glossaries/101/terms': 7,
      '/api/glossaries/102/terms': 1,
    }
    return new Response(JSON.stringify({ items: [], total: totals[url.pathname] }))
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

enableAutoUnmount(afterEach)
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('DomainSubdomainsPanel', () => {
  it('renders generic linked tiles and real aggregate counts, without reading full catalogues', async () => {
    const fetchMock = mockCounts()
    const wrapper = mount(DomainSubdomainsPanel, { props: { domains: children } })
    expect(wrapper.get('[role="status"]').text()).toBe('Loading subdomain counts...')
    await flushPromises()
    expect(wrapper.get('h2').text()).toBe('Subdomains')
    expect(wrapper.get('header p').text()).toBe('This domain contains 8 subdomains.')
    const links = wrapper.findAll('a')
    expect(links.map((link) => link.get('strong').text())).toEqual(
      children.map((child) => child.name),
    )
    expect(links.map((link) => link.attributes('href'))).toEqual(
      children.map((child) => `#domains/${child.id}`),
    )
    expect(links[0].text()).toContain('5 data products')
    expect(links[0].text()).toContain('13 business terms')
    expect(links[1].text()).toContain('1 data product')
    expect(links[1].text()).toContain('1 business term')
    expect(links[2].text()).toContain('0 data products')
    expect(links[2].text()).toContain('0 business terms')
    expect(wrapper.findAll('[data-entity-type="data_domain"][aria-hidden="true"]')).toHaveLength(8)
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.find('button').exists()).toBe(false)
    const urls = fetchMock.mock.calls.map(([url]) => new URL(String(url), 'http://localhost'))
    const productRequests = urls.filter((url) => url.pathname === '/api/data-products/discovery')
    expect(productRequests).toHaveLength(1)
    expect(productRequests[0].searchParams.get('limit')).toBe('1')
    expect(productRequests[0].searchParams.getAll('domain_ids')).toEqual(
      children.map((child) => String(child.id)),
    )
    const termRequests = urls.filter((url) => url.pathname.endsWith('/terms'))
    expect(termRequests).toHaveLength(3)
    expect(
      termRequests.every(
        (url) =>
          url.searchParams.get('limit') === '1' &&
          url.searchParams.get('kinds') === 'business_term',
      ),
    ).toBe(true)
    expect(urls.some((url) => url.pathname.includes('/999/'))).toBe(false)
    wrapper.unmount()
  })

  describe('Subdomain hover previews', () => {
    async function setup(
      options: {
        domains?: Domain[]
        failure?: () => string
        quality?: Partial<DataQualityDomainOverviewItem>
        rect?: DOMRect
        useCasesTotal?: number
      } = {},
    ) {
      const fetchMock = mockCounts(options.failure, options.quality, options.useCasesTotal)
      vi.spyOn(window, 'getComputedStyle').mockImplementation(() => {
        const style = document.createElement('span').style
        style.setProperty('--space-4', '16px')
        style.setProperty('--space-3', '12px')
        return style
      })
      vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
        this: HTMLElement,
      ) {
        if (this.classList.contains('domain-subdomain-tile'))
          return options.rect ?? new DOMRect(300, 450, 180, 88)
        if (this.classList.contains('domain-subdomains')) return new DOMRect(24, 350, 900, 450)
        return new DOMRect(0, 0, 384, 302)
      })
      vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockReturnValue(300)
      const wrapper = mount(DomainSubdomainsPanel, {
        attachTo: document.body,
        props: { domains: options.domains ?? children },
      })
      await flushPromises()
      return { wrapper, fetchMock, tiles: wrapper.findAll('a') }
    }

    function dialog() {
      return document.body.querySelector<HTMLElement>('[role="dialog"]')
    }

    it('loads only the active preview after a restrained hover delay and bridges the pointer gap', async () => {
      vi.useFakeTimers()
      const { tiles, fetchMock } = await setup()
      expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/data-quality/'))).toBe(
        false,
      )
      expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/use-cases'))).toBe(false)
      await tiles[0].trigger('pointerenter', { pointerType: 'mouse' })
      await vi.advanceTimersByTimeAsync(100)
      expect(dialog()).toBeNull()
      await vi.advanceTimersByTimeAsync(50)
      await flushPromises()
      expect(dialog()?.getAttribute('aria-label')).toBe(`${children[0].name} domain preview`)
      tiles[0].element.dispatchEvent(
        new MouseEvent('pointerleave', { relatedTarget: document.body }),
      )
      dialog()?.dispatchEvent(new Event('pointerenter'))
      await vi.advanceTimersByTimeAsync(250)
      expect(dialog()).not.toBeNull()
      dialog()?.dispatchEvent(new Event('pointerleave'))
      await vi.advanceTimersByTimeAsync(199)
      expect(dialog()).not.toBeNull()
      await vi.advanceTimersByTimeAsync(1)
      expect(dialog()).toBeNull()
      const requests = fetchMock.mock.calls.map(([url]) => new URL(String(url), 'http://localhost'))
      expect(requests.filter((url) => url.pathname.includes('/data-quality/'))).toHaveLength(1)
      const useCases = requests.filter((url) => url.pathname === '/api/use-cases')
      expect(useCases).toHaveLength(1)
      expect(useCases[0].searchParams.getAll('domain_ids')).toEqual(['10'])
      expect(useCases[0].searchParams.get('limit')).toBe('1')
    })

    it('opens on focus, exposes real content and metrics, and keeps both navigation links independent', async () => {
      const { tiles } = await setup()
      tiles[0].element.focus()
      await flushPromises()
      const panel = dialog()
      expect(panel?.textContent).toContain(children[0].description)
      expect(panel?.textContent).toContain('78.6%')
      expect(panel?.textContent).toContain('Healthy')
      expect(panel?.textContent).toContain('24/31 assets assessed')
      expect(panel?.querySelector('progress')?.value).toBe(78.6)
      expect([...panel!.querySelectorAll('dd')].map((item) => item.textContent?.trim())).toEqual([
        '5',
        '4',
        '13',
      ])
      expect(panel?.querySelectorAll('[data-entity-type]')).toHaveLength(4)
      expect(panel?.contains(tiles[0].element)).toBe(false)
      expect(tiles[0].attributes('aria-controls')).toBe(panel?.id)
      expect(tiles[0].attributes('aria-describedby')).toBe(panel?.querySelector('p')?.id)
      const details = panel?.querySelector<HTMLAnchorElement>('a')
      expect(details?.getAttribute('href')).toBe(tiles[0].attributes('href'))
      const tileClick = new MouseEvent('click', { bubbles: true, cancelable: true })
      tiles[0].element.dispatchEvent(tileClick)
      expect(tileClick.defaultPrevented).toBe(false)
      const detailsClick = new MouseEvent('click', { bubbles: true, cancelable: true })
      details?.dispatchEvent(detailsClick)
      expect(detailsClick.defaultPrevented).toBe(false)
      await flushPromises()
      expect(dialog()).toBeNull()
    })

    it('supports Tab into details, Shift-Tab back, forward to the next tile and Escape without reopening', async () => {
      const { tiles } = await setup()
      tiles[0].element.focus()
      await flushPromises()
      await tiles[0].trigger('keydown', { key: 'Tab' })
      expect(document.activeElement).toBe(dialog()?.querySelector('a'))
      document.activeElement?.dispatchEvent(
        new KeyboardEvent('keydown', {
          key: 'Tab',
          shiftKey: true,
          bubbles: true,
          cancelable: true,
        }),
      )
      expect(document.activeElement).toBe(tiles[0].element)
      await tiles[0].trigger('keydown', { key: 'Tab' })
      document.activeElement?.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true }),
      )
      await flushPromises()
      expect(document.activeElement).toBe(tiles[1].element)
      expect(document.body.querySelectorAll('[role="dialog"]')).toHaveLength(1)
      expect(dialog()?.getAttribute('aria-label')).toContain(children[1].name)
      await tiles[1].trigger('keydown', { key: 'Tab' })
      document.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }),
      )
      await flushPromises()
      expect(dialog()).toBeNull()
      expect(document.activeElement).toBe(tiles[1].element)
      expect(tiles[1].attributes('aria-expanded')).toBe('false')
    })

    it('cancels a stale hover when another tile gains focus and clears pending timers on unmount', async () => {
      vi.useFakeTimers()
      const { wrapper, tiles } = await setup()
      await tiles[0].trigger('pointerenter', { pointerType: 'mouse' })
      tiles[1].element.focus()
      await vi.advanceTimersByTimeAsync(200)
      await flushPromises()
      expect(dialog()?.getAttribute('aria-label')).toContain(children[1].name)
      expect(document.body.querySelectorAll('[role="dialog"]')).toHaveLength(1)
      // Track the preview's pending timers separately from the DOM environment's work.
      const schedule = vi.spyOn(globalThis, 'setTimeout')
      tiles[1].element.dispatchEvent(
        new MouseEvent('pointerleave', { relatedTarget: document.body }),
      )
      await tiles[2].trigger('pointerenter', { pointerType: 'mouse' })
      const previewTimers = schedule.mock.calls.flatMap(([, delay], index) =>
        delay === 150 || delay === 200 ? [schedule.mock.results[index].value] : [],
      )
      expect(previewTimers).toHaveLength(2)
      const cancel = vi.spyOn(globalThis, 'clearTimeout')
      wrapper.unmount()
      for (const timer of previewTimers) expect(cancel).toHaveBeenCalledWith(timer)
      await vi.advanceTimersByTimeAsync(500)
      expect(dialog()).toBeNull()
    })

    it('deduplicates in-flight requests and caches successful responses after reopening', async () => {
      const { tiles, fetchMock } = await setup()
      const originalFetch = fetch
      let finish: ((response: Response) => void) | undefined
      const previewFetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) =>
        String(input).includes('/data-quality/')
          ? new Promise<Response>((resolve) => {
              finish = resolve
            })
          : originalFetch(input, init),
      )
      vi.stubGlobal('fetch', previewFetch)
      await tiles[0].trigger('focus')
      await flushPromises()
      expect(dialog()?.querySelector('[role="status"]')?.textContent).toContain(
        'Loading domain preview',
      )
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
      await tiles[0].trigger('focus')
      await flushPromises()
      expect(finish).toBeDefined()
      finish!(new Response(JSON.stringify({ items: [qualityFixture], total: 1 })))
      await flushPromises()
      expect(
        previewFetch.mock.calls.filter(([url]) => String(url).includes('/data-quality/')),
      ).toHaveLength(1)
      expect(dialog()?.textContent).toContain('78.6%')
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
      await tiles[0].trigger('focus')
      await flushPromises()
      expect(dialog()?.textContent).toContain('78.6%')
      expect(
        fetchMock.mock.calls.filter(([url]) => String(url).includes('/use-cases')),
      ).toHaveLength(1)
    })

    it('uses singular metric names and keeps unavailable tile counts unknown in the preview', async () => {
      const first = await setup({ domains: [children[1]], useCasesTotal: 1 })
      first.tiles[0].element.focus()
      await flushPromises()
      expect([...dialog()!.querySelectorAll('dt')].map((item) => item.textContent?.trim())).toEqual(
        ['Data product', 'Use case', 'Business term'],
      )
      first.wrapper.unmount()
      const second = await setup({ failure: () => '/api/data-products/discovery' })
      second.tiles[0].element.focus()
      await flushPromises()
      expect([...dialog()!.querySelectorAll('dd')].map((item) => item.textContent?.trim())).toEqual(
        ['—', '4', '—'],
      )
    })

    it.each([null, '0'])(
      'keeps absent scores distinct from an actual zero score (%s)',
      async (score) => {
        const { tiles } = await setup({
          domains: [{ ...children[0], description: '' }],
          quality: {
            score,
            rag_status: score === null ? 'unknown' : 'red',
            assessed_assets: 0,
            total_assets: 0,
          },
        })
        tiles[0].element.focus()
        await flushPromises()
        expect(dialog()?.textContent).toContain('No description available.')
        expect(dialog()?.textContent).toContain(score === null ? 'Not assessed' : 'Critical')
        expect(dialog()?.textContent?.includes('0%')).toBe(score !== null)
        expect(dialog()?.querySelector('progress') === null).toBe(score === null)
      },
    )

    it('retains the details action on failure and retries without showing fabricated values', async () => {
      let failedPath = '/api/data-quality/domains/overview'
      const { tiles } = await setup({ failure: () => failedPath })
      tiles[0].element.focus()
      await flushPromises()
      expect(dialog()?.querySelector('[role="alert"]')?.textContent).toContain(
        'Preview information could not be loaded.',
      )
      expect(dialog()?.textContent).toContain('Unavailable')
      expect(dialog()?.querySelector('a')?.getAttribute('href')).toBe('#domains/10')
      expect(dialog()?.textContent).not.toContain('0%')
      expect([...dialog()!.querySelectorAll('dd')].map((item) => item.textContent?.trim())).toEqual(
        ['5', '—', '13'],
      )
      failedPath = ''
      dialog()?.querySelector('button')?.click()
      await flushPromises()
      expect(dialog()?.querySelector('[role="alert"]')).toBeNull()
      expect(dialog()?.textContent).toContain('78.6%')
    })

    it.each([
      { rect: new DOMRect(-5, 450, 180, 88), above: true },
      { rect: new DOMRect(950, 450, 60, 88), above: true },
      { rect: new DOMRect(300, 20, 180, 88), above: false },
    ])(
      'shifts at viewport edges and flips below when needed ($rect.x, $rect.y)',
      async ({ rect, above }) => {
        const { tiles } = await setup({ rect })
        tiles[0].element.focus()
        await flushPromises()
        const panel = dialog()!
        expect(panel.classList.contains('domain-preview--above')).toBe(above)
        expect(parseFloat(panel.style.left)).toBeGreaterThanOrEqual(16)
        expect(parseFloat(panel.style.left) + 384).toBeLessThanOrEqual(window.innerWidth - 16)
        expect(parseFloat(panel.style.top)).toBeGreaterThanOrEqual(16)
        expect(parseFloat(panel.style.maxHeight)).toBeGreaterThan(0)
      },
    )

    it('preserves direct single-tap navigation and never opens previews for coarse pointer hover', async () => {
      vi.useFakeTimers()
      const { tiles } = await setup()
      await tiles[0].trigger('pointerenter', { pointerType: 'touch' })
      await tiles[0].trigger('pointerdown', { pointerType: 'touch' })
      tiles[0].element.focus()
      const click = new MouseEvent('click', { bubbles: true, cancelable: true })
      tiles[0].element.dispatchEvent(click)
      expect(click.defaultPrevented).toBe(false)
      await vi.advanceTimersByTimeAsync(300)
      expect(dialog()).toBeNull()
      vi.stubGlobal('matchMedia', () => ({ matches: true }))
      await tiles[1].trigger('pointerenter', { pointerType: 'mouse' })
      await vi.advanceTimersByTimeAsync(300)
      expect(dialog()).toBeNull()
    })
  })

  it('uses singular copy for one child and an explicit empty state for none', async () => {
    mockCounts()
    const wrapper = mount(DomainSubdomainsPanel, { props: { domains: children.slice(0, 1) } })
    await flushPromises()
    expect(wrapper.get('header p').text()).toBe('This domain contains 1 subdomain.')
    await wrapper.setProps({ domains: [] })
    expect(wrapper.text()).toContain('This domain contains 0 subdomains.')
    expect(wrapper.text()).toContain('No subdomains have been added to this domain.')
    expect(wrapper.find('.domain-subdomains__grid').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps hierarchy loading and retryable errors distinct from an empty hierarchy', async () => {
    const fetchMock = mockCounts()
    const wrapper = mount(DomainSubdomainsPanel, { props: { domains: [], loading: true } })
    expect(wrapper.get('[role="status"]').text()).toBe('Loading subdomains...')
    expect(wrapper.text()).not.toContain('No subdomains')
    await wrapper.setProps({ loading: false, error: 'Unavailable' })
    expect(wrapper.get('[role="alert"]').text()).toContain('Domain hierarchy could not be loaded.')
    expect(wrapper.text()).not.toContain('This domain contains 0')
    await wrapper.get('button').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
    expect(fetchMock).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it.each(['/api/data-products/discovery', '/api/glossaries/100/terms'])(
    'retains links and retries unavailable counts from %s without inventing zeroes',
    async (path) => {
      let failedPath = path
      mockCounts(() => failedPath)
      const wrapper = mount(DomainSubdomainsPanel, { props: { domains: children } })
      await flushPromises()
      expect(wrapper.get('[role="alert"]').text()).toContain(
        'Subdomain counts could not be loaded.',
      )
      expect(wrapper.findAll('a')).toHaveLength(8)
      expect(wrapper.findAll('a')[0].text()).toContain('data products unavailable')
      expect(wrapper.findAll('a')[0].text()).not.toContain('0 data products')
      failedPath = ''
      await wrapper.get('button').trigger('click')
      await flushPromises()
      expect(wrapper.find('[role="alert"]').exists()).toBe(false)
      expect(wrapper.findAll('a')[0].text()).toContain('13 business terms')
      wrapper.unmount()
    },
  )

  it('discards counts belonging to the previous parent after navigation', async () => {
    // A detail-page route reuses the panel while old glossary totals may still be in flight.
    mockCounts()
    const originalFetch = fetch
    let finish: ((response: Response) => void) | undefined
    vi.stubGlobal('fetch', (input: RequestInfo | URL) =>
      String(input).includes('/glossaries/100/terms')
        ? new Promise<Response>((resolve) => {
            finish = resolve
          })
        : originalFetch(input),
    )
    const wrapper = mount(DomainSubdomainsPanel, { props: { domains: children.slice(0, 1) } })
    await flushPromises()
    await wrapper.setProps({ domains: children.slice(1, 2) })
    await flushPromises()
    expect(wrapper.get('a').text()).toContain('1 business term')
    expect(finish).toBeDefined()
    finish!(new Response(JSON.stringify({ items: [], total: 6 })))
    await flushPromises()
    expect(wrapper.get('a').text()).toContain('1 business term')
    wrapper.unmount()
  })
})

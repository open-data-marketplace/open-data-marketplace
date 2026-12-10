import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DeveloperPortal from './DeveloperPortal.vue'
import { referenceFixture } from './developerApiReference.fixture'

beforeEach(() => {
  // Overview destinations resolve only after loading the deployed operation catalogue.
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json(referenceFixture())),
  )
})
afterEach(() => vi.unstubAllGlobals())

function mountPortal() {
  // Model the Marketplace dispatcher updating its query after the portal requests navigation.
  const page = mount(DeveloperPortal, {
    props: {
      onNavigate: (route: string) => void page.setProps({ routeQuery: route.split('?')[1] ?? '' }),
    },
  })
  return page
}

describe('Developer portal overview', () => {
  it('opens the first-call guide and returns to the capability cards', async () => {
    // Integrators can reach the authenticated example from the primary overview action.
    const page = mountPortal()
    await page.get('button.button-primary').trigger('click')
    expect(page.get('pre').text()).toContain('$BASE_URL/application/data-products')
    expect(page.get('pre').text()).toContain('Bearer $APPLICATION_TOKEN')
    await page.get('#overview').trigger('click')
    expect(page.text()).toContain('Catalog scanning')
    page.unmount()
  })

  it.each([true, false])(
    'reports the outcome of copying the quickstart request (%s)',
    async (success) => {
      // The clipboard receives an executable command and the page explains a denied write.
      const writeText = vi.fn(async () => {
        if (!success) throw new Error('Clipboard unavailable')
      })
      vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } })
      const page = mountPortal()
      try {
        await page.get('#guides').trigger('click')
        await page.get('[aria-label="Copy cURL request"]').trigger('click')
        await flushPromises()
        expect(writeText).toHaveBeenCalledWith(page.get('pre').text())
        expect(page.get(success ? '[role="status"]' : '[role="alert"]').text()).toContain(
          success ? 'Request copied.' : 'Could not copy the request.',
        )
      } finally {
        page.unmount()
        vi.unstubAllGlobals()
      }
    },
  )

  it('opens both publishing guides and shows the request for the selected workflow', async () => {
    // Selecting a guide updates the shareable destination and replaces its request and response.
    const page = mountPortal()
    await page.get('#guides').trigger('click')
    const product = page.get('a[href$="guide=publish-product"]')
    await product.trigger('click')
    await flushPromises()
    expect(page.get('article h2').text()).toBe('Publish a Data Product')
    expect(page.get('pre').text()).toContain('Idempotency-Key: $IDEMPOTENCY_KEY')
    expect(page.get('[aria-label="Example response"]').text()).toContain('202 Accepted')

    const quality = page.get('a[href$="guide=publish-quality"]')
    await quality.trigger('click')
    await flushPromises()
    expect(page.get('a[href$="guide=publish-quality"]').attributes('aria-current')).toBe('page')
    expect(page.get('article h2').text()).toBe('Publish a Quality Result')
    expect(page.get('pre').text()).toContain('/checks/$CHECK_ID/results')
    expect(page.get('pre').text()).toContain('backend-owned guide payload')
    expect(page.get('[aria-label="Example response"]').text()).toContain('201 Created')
    expect(page.emitted('navigate')).toContainEqual([
      'developer-portal?section=guides&guide=publish-quality',
    ])
    page.unmount()
  })

  it('opens the API preview for the capability selected on the overview', async () => {
    // Each card must take the integrator to its own endpoint.
    const page = mountPortal()
    await page.get('[aria-label="View Data Quality API"]').trigger('click')
    await flushPromises()
    expect(page.get('#developer-reference-operation').text()).toBe('List Quality Checks')
    expect(page.text()).toContain('/application/data-quality/checks')
    expect(page.emitted('navigate')).toEqual([
      ['developer-portal?section=reference&operation=group%3Aquality'],
    ])
    page.unmount()
  })

  it.each([
    ['Glossaries and Terms', 'list-glossaries', 'List Glossaries', '/application/glossaries'],
    [
      'Domain responsibilities',
      'list-domain-responsibilities',
      'List domain responsibilities',
      '/application/domain/responsibilities',
    ],
  ])('opens %s discovery from its overview card', async (title, operation, heading, path) => {
    // New read capabilities lead to their own shareable reference, without implying write access.
    const page = mountPortal()
    await page.get(`[aria-label="View ${title} API"]`).trigger('click')
    await flushPromises()
    expect(page.get('#developer-reference-operation').text()).toBe(heading)
    expect(page.text()).toContain(path)
    expect(page.emitted('navigate')).toContainEqual([
      `developer-portal?section=reference&operation=${encodeURIComponent(`group:${operation === 'list-glossaries' ? 'glossaries' : 'responsibilities'}`)}`,
    ])
    page.unmount()
  })

  it.each([
    ['Issues', 'List Issues'],
    ['Lineage', 'Read persisted Asset lineage'],
    ['Manual Asset maintenance', 'Read Manual Assets'],
  ])('includes %s in the overview and opens its deployed API group', async (title, heading) => {
    // Every current application API area needs an entry point, including persisted lineage and source-specific maintenance.
    const page = mountPortal()
    await page.get(`[aria-label="View ${title} API"]`).trigger('click')
    await flushPromises()
    expect(page.get('#developer-reference-operation').text()).toBe(heading)
    page.unmount()
  })

  it('keeps retired guides out of the portal and falls back to Quickstart', async () => {
    const page = mountPortal()
    expect(page.find('[aria-label="View Design imports API"]').exists()).toBe(false)
    await page.setProps({ routeQuery: 'section=guides&guide=design-imports' })
    expect(page.get('article h2').text()).toBe('Make your first API call')
    expect(page.find('a[href$="guide=design-imports"]').exists()).toBe(false)
    page.unmount()
  })
})

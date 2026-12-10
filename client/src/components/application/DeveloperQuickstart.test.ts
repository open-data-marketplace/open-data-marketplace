import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import DeveloperQuickstart from './DeveloperQuickstart.vue'
import { referenceFixture } from './developerApiReference.fixture'
import AppSelect from '../shared/AppSelect.vue'

enableAutoUnmount(afterEach)
afterEach(() => vi.unstubAllGlobals())

it('keeps the first-call guide available without downloading the full schema', () => {
  // Registration and the initial read example need no large documentation request.
  const fetcher = vi.fn()
  vi.stubGlobal('fetch', fetcher)
  const page = mount(DeveloperQuickstart, {
    props: { guideId: 'quickstart', requestExample: 'curl first-call' },
  })
  expect(page.get('pre').text()).toBe('curl first-call')
  expect(fetcher).not.toHaveBeenCalled()
})

it('retries failed guide discovery and uses the deployed example without executing it', async () => {
  // A missing contract cannot expose a stale sample or an enabled copy action for an empty request.
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockResolvedValueOnce(Response.json(referenceFixture()))
  vi.stubGlobal('fetch', fetcher)
  const page = mount(DeveloperQuickstart, {
    props: { guideId: 'publish-product', requestExample: 'unused' },
  })
  await flushPromises()
  expect(page.get('[role="alert"]').text()).toContain('could not be loaded')
  expect(page.get('[aria-label="Copy cURL request"]').attributes('disabled')).toBeDefined()
  await page
    .findAll('button')
    .find((button) => button.text() === 'Retry')!
    .trigger('click')
  await flushPromises()
  expect(page.get('pre').text()).toContain('backend-owned guide payload')
  expect(page.text()).toContain('draft-only integration keeps an acknowledged draft')
  expect(page.get('[aria-label="Copy cURL request"]').attributes('disabled')).toBeUndefined()
  expect(fetcher.mock.calls.every((args) => args[0] === '/api/openapi.json')).toBe(true)
})

it('does not show stale clipboard feedback after switching publishing guides', async () => {
  // Completion of a Product copy cannot claim the subsequently displayed Quality request was copied.
  let complete!: () => void
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json(referenceFixture())),
  )
  vi.stubGlobal('navigator', {
    clipboard: {
      writeText: vi.fn(
        () =>
          new Promise<void>((resolve) => {
            complete = resolve
          }),
      ),
    },
  })
  const page = mount(DeveloperQuickstart, {
    props: { guideId: 'publish-product', requestExample: 'unused' },
  })
  await flushPromises()
  await page.get('[aria-label="Copy cURL request"]').trigger('click')
  await page.setProps({ guideId: 'publish-quality' })
  complete()
  await flushPromises()
  expect(page.text()).not.toContain('Request copied.')
  expect(page.get('[aria-label="Copy cURL request"]').text()).toBe('Copy')
})

it.each([
  ['asset-ownership', 'Update Asset ownership', '/application/assets', 'asset_ownership_write'],
  [
    'asset-description',
    'Update an Asset description',
    '/application/assets',
    'asset_metadata_write',
  ],
  [
    'catalog-scanning',
    'Scan an authorized catalog',
    '/application/scan-scope',
    'catalog_scan_submit',
  ],
  [
    'manual-assets',
    'Maintain Manual Source Assets',
    '/manual-sources/$SOURCE_CODE/assets',
    'manual_asset_maintenance',
  ],
  [
    'create-glossary-term',
    'Create a Glossary and draft Term',
    '/application/domain/responsibilities',
    'business_term_create_draft',
  ],
  [
    'relationships-lineage',
    'Read relationships and lineage',
    '/application/assets',
    'lineage_read',
  ],
  [
    'edit-publish-term',
    'Edit and publish Term content',
    '/application/business-terms/$TERM_ID/working',
    'glossary_publish',
  ],
  [
    'issue-progress',
    'Report an Issue and submit progress',
    '/application/issues',
    'issue_workflow_write',
  ],
])('opens the %s walkthrough from its stable destination', async (guideId, title, path, text) => {
  // Every new guide loads deployed operations without performing the illustrated write or read.
  const fetcher = vi.fn(async () => Response.json(referenceFixture()))
  vi.stubGlobal('fetch', fetcher)
  const page = mount(DeveloperQuickstart, { props: { guideId, requestExample: 'unused' } })
  await flushPromises()
  expect(page.get('article h2').text()).toBe(title)
  expect(page.get('[aria-label="cURL request"]').text()).toContain(path)
  expect(page.text()).toContain(text)
  expect(fetcher.mock.calls).toHaveLength(1)
  expect(fetcher).toHaveBeenCalledWith(
    '/api/openapi.json',
    expect.objectContaining({ signal: expect.any(AbortSignal) }),
  )
})

it('selects deployed request bodies, resets steps between guides and ignores late copy feedback', async () => {
  // A copied Asset request cannot report success for a later request step or another guide.
  let finish!: () => void
  vi.stubGlobal('navigator', {
    clipboard: {
      writeText: vi.fn(
        () =>
          new Promise<void>((resolve) => {
            finish = resolve
          }),
      ),
    },
  })
  const fetcher = vi.fn(async () => Response.json(referenceFixture()))
  vi.stubGlobal('fetch', fetcher)
  const page = mount(DeveloperQuickstart, {
    props: { guideId: 'asset-ownership', requestExample: 'unused' },
  })
  await flushPromises()
  await page.get('[aria-label="Copy cURL request"]').trigger('click')
  page.findComponent(AppSelect).vm.$emit('update:modelValue', 2)
  await flushPromises()
  finish()
  await flushPromises()
  expect(page.get('[aria-label="cURL request"]').text()).toContain('/assets/$ASSET_ID/ownership')
  expect(page.get('[aria-label="cURL request"]').text()).toContain('backend-owned guide payload')
  expect(page.text()).not.toContain('Request copied.')
  await page.setProps({ guideId: 'create-glossary-term' })
  expect(page.get('[aria-label="cURL request"]').text()).toContain('/domain/responsibilities')
  expect(fetcher).toHaveBeenCalledTimes(1)
})

it('explains unavailable deployed operations and keeps copying disabled', async () => {
  // A guide must never synthesize an authoring endpoint omitted by the deployed backend.
  const contract = referenceFixture()
  delete contract.paths['/application/assets']
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json(contract)),
  )
  const page = mount(DeveloperQuickstart, {
    props: { guideId: 'asset-ownership', requestExample: 'unused' },
  })
  await flushPromises()
  expect(page.text()).toContain('unavailable in this deployment')
  expect(page.get('[aria-label="Copy cURL request"]').attributes('disabled')).toBeDefined()
})

it.each([
  ['edit-publish-term', 2, 'If-Match: $ETAG', 'Publish the exact draft'],
  ['issue-progress', 0, 'Idempotency-Key: $IDEMPOTENCY_KEY', 'Report with a durable request key'],
])('keeps %s write guards in deployed examples', async (guideId, index, header, title) => {
  // Integrations must copy the concurrency or retry header required by their selected write.
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json(referenceFixture())),
  )
  const page = mount(DeveloperQuickstart, { props: { guideId, requestExample: 'unused' } })
  await flushPromises()
  page.findComponent(AppSelect).vm.$emit('update:modelValue', index)
  await flushPromises()
  expect(page.get('[aria-label="cURL request"]').text()).toContain(header)
  expect(page.findAll('article a').some((link) => link.text() === `API reference: ${title}`)).toBe(
    true,
  )
})

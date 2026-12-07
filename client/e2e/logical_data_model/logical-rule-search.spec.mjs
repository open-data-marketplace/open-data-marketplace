import { mkdir, readFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const logical = JSON.parse(
  await readFile(new URL('../fixtures/logical-detail-responses.json', import.meta.url), 'utf8'),
)
const output = process.env.E2E_ARTIFACT_DIR ?? '../test-results/search-sidebar/logical'
const items = [
  {
    entity_type: 'logical_data_model',
    id: 3,
    logical_model_id: 3,
    domain_id: 11,
    application_domain_id: 21,
    title: 'Party model',
    subtitle: 'PARTY',
    description: 'Customer concepts and definitions.',
    status: 'published',
  },
  {
    entity_type: 'logical_entity',
    id: 11,
    logical_model_id: 3,
    domain_id: 11,
    application_domain_id: 21,
    title: 'Customer',
    subtitle: 'CUSTOMER · Party model',
    description: 'A party receiving our products.',
    status: 'published',
  },
  {
    entity_type: 'logical_attribute',
    id: 31,
    logical_model_id: 3,
    domain_id: 11,
    application_domain_id: 21,
    title: 'Customer identifier',
    subtitle: 'CUSTOMER_ID · Customer → Party model',
    description: 'The stable identifier of a customer.',
    status: 'published',
  },
  {
    entity_type: 'business_rule',
    id: 7,
    title: 'Customer eligibility',
    subtitle: 'BR-CUSTOMER · Version 2',
    description: 'A customer must have a valid identifier.',
    domain_id: 11,
    domain_name: 'Customer',
    owner_id: 1,
    owner_name: 'Test Owner',
    status: 'draft',
  },
]
const counts = {
  logical_data_models: 1,
  logical_entities: 1,
  logical_attributes: 1,
  business_rules: 1,
  data_assets: 0,
  data_products: 0,
  business_terms: 0,
  critical_data_elements: 0,
  domains: 0,
  use_cases: 0,
  glossaries: 0,
  users: 0,
}
async function fixture(page) {
  // Reuse the reviewed signed-in shell; search projections are isolated from live catalogue data.
  await uxCatalogue(page)
  const state = { mode: 'results', requests: [], release: null, items: [...items] }
  await page.route('**/api/search**', async (route) => {
    const url = new URL(route.request().url())
    state.requests.push(url)
    if (state.mode === 'loading')
      await new Promise((resolve) => {
        state.release = resolve
      })
    if (state.mode === 'error')
      return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
    const type = url.searchParams.get('entity_type')
    // Evaluate catalogue filters before counts and paging, as the real API does.
    const corpus =
      state.mode === 'empty'
        ? []
        : state.items.filter(
            (item) =>
              (!url.searchParams.has('application_domain_ids') ||
                url.searchParams
                  .getAll('application_domain_ids')
                  .includes(String(item.application_domain_id))) &&
              (!url.searchParams.has('domain_ids') ||
                url.searchParams.getAll('domain_ids').includes(String(item.domain_id))) &&
              (!url.searchParams.has('owner_ids') ||
                url.searchParams.getAll('owner_ids').includes(String(item.owner_id))) &&
              (!url.searchParams.has('statuses') ||
                url.searchParams.getAll('statuses').includes(item.status)),
          )
    const selected = url.searchParams.getAll('content_types')
    const results = corpus.filter(
      (item) =>
        (!type || item.entity_type === type) &&
        (!selected.length || selected.includes(item.entity_type)),
    )
    const currentCounts = {
      ...counts,
      ...Object.fromEntries(
        [
          ['logical_data_model', 'logical_data_models'],
          ['logical_entity', 'logical_entities'],
          ['logical_attribute', 'logical_attributes'],
          ['business_rule', 'business_rules'],
        ].map(([kind, key]) => [key, corpus.filter((item) => item.entity_type === kind).length]),
      ),
    }
    if (url.pathname.endsWith('/suggestions')) return route.fulfill({ json: results })
    return route.fulfill({
      json: {
        query: url.searchParams.get('q'),
        total: results.length,
        results: type
          ? results.slice(
              Number(url.searchParams.get('offset') ?? 0),
              Number(url.searchParams.get('offset') ?? 0) +
                Number(url.searchParams.get('limit') ?? 20),
            )
          : results,
        counts: currentCounts,
        facets: {
          domains: [{ id: 11, label: 'Customer', count: results.length }],
          application_domains: [{ id: 21, label: 'Customer application', count: 3 }],
          source_systems: [],
          owners: [{ id: 1, label: 'Test Owner', count: 1 }],
          statuses: type
            ? [{ value: type === 'business_rule' ? 'draft' : 'published', count: results.length }]
            : [],
        },
      },
    })
  })
  await page.route('**/api/logical-data-models/**', async (route) => {
    // Exact concept navigation renders the existing detail page, rather than stopping at a URL assertion.
    const path = new URL(route.request().url()).pathname
    const body = path.endsWith('/entities/11')
      ? logical.entity
      : path.endsWith('/attributes/31')
        ? logical.attribute
        : path.endsWith('/entities')
          ? logical.entities
          : path.endsWith('/attributes')
            ? logical.modelAttributes
            : null
    return route.fulfill(body ? { json: body } : { status: 404, json: { detail: 'Not found' } })
  })
  await mkdir(output, { recursive: true })
  return state
}

for (const [width, height] of [
  [1440, 900],
  [1920, 1080],
  [768, 1024],
  [390, 844],
]) {
  for (const theme of ['light', 'dark']) {
    test(`logical and Rule search ${width} ${theme}`, async ({ page }) => {
      const state = await fixture(page)
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.setViewportSize({ width, height })
      await page.goto('/#search?q=customer')
      await page.evaluate((theme) => {
        document.documentElement.dataset.theme = theme
      }, theme)
      await expect(page.locator('.universal-result-row')).toHaveCount(4)
      const ruleRow = page.locator('[data-entity-type="business_rule"]')
      await expect(ruleRow.locator('.marketplace-status-badge')).toBeVisible()
      await expect(ruleRow.locator('.universal-result-context')).toBeVisible()
      await expect(
        page.getByText('CUSTOMER_ID · Customer → Party model', { exact: true }),
      ).toBeVisible()
      await expect(page.getByText('BR-CUSTOMER · Version 2', { exact: true })).toBeVisible()
      await expect(
        page.locator('.universal-result-row').filter({ hasText: 'Customer eligibility' }),
      ).toContainText('Draft')
      await expect(
        page.locator('a[href="#logical-data-models/3/attributes/31"]').first(),
      ).toHaveText('Customer identifier')
      await expect(page.locator('a[href="#business-rules/7"]').first()).toHaveText(
        'Customer eligibility',
      )
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true)
      await expect(page.locator('.search-content-tabs')).toHaveCount(0)
      await page.screenshot({ path: `${output}/grouped-${width}-${theme}.png`, fullPage: true })
      await page.getByRole('combobox', { name: 'Search scope', exact: true }).click()
      await page.getByRole('option', { name: 'Logical Attributes', exact: true }).click()
      await expect(page).toHaveURL(/type=logical-attributes/)
      await expect(page.locator('.universal-result-row')).toHaveCount(1)
      expect(
        state.requests.some((url) => url.searchParams.get('entity_type') === 'logical_attribute'),
      ).toBe(true)
      await page.getByRole('link', { name: 'Customer identifier', exact: true }).click()
      await expect(page).toHaveURL(/#logical-data-models\/3\/attributes\/31$/)
      await expect(
        page.getByRole('heading', { name: 'Customer identifier', exact: true }),
      ).toBeVisible()
      expect(errors).toEqual([])
    })
  }
}

test('discovery scopes and keyboard suggestions retain exact context', async ({ page }) => {
  // The selected scope is shared by autocomplete, Enter submission and full result navigation.
  await fixture(page)
  await page.goto('/#discover')
  await page.locator('#search-scope').click()
  await page.getByRole('option', { name: 'Logical Attributes', exact: true }).click()
  await page.locator('#marketplace-search').fill('customer')
  await page.clock.runFor(270)
  await expect(page.locator('.marketplace-typeahead__option')).toHaveCount(1)
  await expect(page.locator('.marketplace-typeahead__option')).toContainText(
    'Customer → Party model',
  )
  await page.screenshot({ path: `${output}/suggestions.png` })
  await page.locator('#marketplace-search').press('ArrowDown')
  await page.locator('#marketplace-search').press('Enter')
  await expect(page).toHaveURL(/#logical-data-models\/3\/attributes\/31$/)
  await expect(
    page.getByRole('heading', { name: 'Customer identifier', exact: true }),
  ).toBeVisible()
})

test('search loading, empty and error states remain usable for new content types', async ({
  page,
}) => {
  const state = await fixture(page)
  state.mode = 'loading'
  await page.goto('/#search?q=customer&type=logical-attributes', { waitUntil: 'domcontentloaded' })
  await expect(page.locator('.search-loading, .search-skeleton').first()).toBeVisible()
  state.mode = 'empty'
  state.release?.()
  await expect(page.getByRole('heading', { name: 'No results for “customer”' })).toBeVisible()
  state.mode = 'error'
  await page.reload()
  await expect(page.getByRole('button', { name: /retry|try again/i })).toBeVisible()
  state.mode = 'results'
  await page.getByRole('button', { name: /retry|try again/i }).click()
  await expect(page.locator('.universal-result-row')).toHaveCount(1)
})

for (const [kind, slug, label] of [
  ['logical_data_model', 'logical-data-models', 'Logical Data Models'],
  ['logical_entity', 'logical-entities', 'Logical Entities'],
  ['logical_attribute', 'logical-attributes', 'Logical Attributes'],
  ['business_rule', 'business-rules', 'Business Rules'],
]) {
  test(`Discover and navigation search agree for ${kind}`, async ({ page }) => {
    // Both entry points submit the same category and restore it from a bookmarked results URL.
    const state = await fixture(page)
    for (const entry of ['discover', 'navigation']) {
      await page.goto('/#discover')
      if (entry === 'navigation')
        await page.locator('.personal-navigation a[aria-label="Search Marketplace"]').click()
      const id = entry === 'discover' ? '#search-scope' : '#navigation-search-scope'
      await page.locator(id).click()
      await page.getByRole('option', { name: label, exact: true }).click()
      const input =
        entry === 'discover'
          ? page.locator('#marketplace-search')
          : page.getByRole('combobox', { name: 'Search the Marketplace', exact: true })
      await input.fill('customer')
      await page.clock.runFor(270)
      await expect(page.locator('.marketplace-typeahead__option')).toHaveCount(1)
      await input.press('Enter')
      await expect(page).toHaveURL(new RegExp(`type=${slug}`))
      await expect(page.locator('.universal-result-row')).toHaveCount(1)
      await expect(page.locator('#navigation-search-scope')).toContainText(label)
      await page.reload()
      await expect(page.locator('#navigation-search-scope')).toContainText(label)
      expect(state.requests.some((url) => url.searchParams.get('entity_type') === kind)).toBe(true)
    }
  })
}

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [390, 844, 'dark'],
]) {
  test(`navigation suggestions open exact concepts ${width} ${theme}`, async ({ page }) => {
    // Navigation autocomplete shares Discover's keyboard selection and logical-context preview.
    await fixture(page)
    await page.setViewportSize({ width, height })
    await page.goto('/#search?type=logical-attributes')
    await page.evaluate((theme) => {
      document.documentElement.dataset.theme = theme
    }, theme)
    const input = page.getByRole('combobox', { name: 'Search the Marketplace', exact: true })
    await input.fill('customer')
    await page.clock.runFor(270)
    await expect(page.locator('.marketplace-typeahead__option')).toContainText(
      'Customer → Party model',
    )
    await expect(input).toHaveAttribute('aria-expanded', 'true')
    await page.screenshot({
      path: `${output}/navigation-suggestions-${width}-${theme}.png`,
      fullPage: true,
    })
    await input.press('Escape')
    await expect(input).toHaveAttribute('aria-expanded', 'false')
    await input.blur()
    await input.focus()
    await page.clock.runFor(270)
    await input.press('ArrowDown')
    await input.press('Enter')
    await expect(page).toHaveURL(/#logical-data-models\/3\/attributes\/31$/)
    await expect(
      page.getByRole('heading', { name: 'Customer identifier', exact: true }),
    ).toBeVisible()
  })
}

test('scope changes clear inapplicable filters and Back restores a bookmarked Rule search', async ({
  page,
}) => {
  // A Rule Owner filter must not make logical results disappear after changing category.
  await fixture(page)
  await page.goto(
    '/#search?q=customer&type=business-rules&domain_ids=11&owner_ids=1&statuses=draft',
  )
  await expect(page.locator('.universal-result-row')).toHaveCount(1)
  await expect(page.getByRole('checkbox', { name: 'Test Owner (1)', exact: true })).toBeChecked()
  await page.reload()
  await expect(page.getByRole('checkbox', { name: 'Test Owner (1)', exact: true })).toBeChecked()
  await page.locator('#navigation-search-scope').click()
  await page.getByRole('option', { name: 'Logical Attributes', exact: true }).click()
  await expect(page.locator('.universal-result-row')).toHaveCount(1)
  expect(page.url()).toContain('domain_ids=11')
  expect(page.url()).not.toContain('owner_ids')
  expect(page.url()).not.toContain('statuses')
  await page.goBack()
  await expect(page.locator('#navigation-search-scope')).toContainText('Business Rules')
  await expect(page.getByRole('checkbox', { name: 'Test Owner (1)', exact: true })).toBeChecked()
})

test('grouped content filters and paged logical URLs survive reload', async ({ page }) => {
  // Content selection and the exact paged offset remain repeatable through bookmarked URLs.
  const state = await fixture(page)
  await page.goto('/#search?q=customer&content_types=logical_attribute')
  await expect(page.locator('.universal-result-row')).toHaveCount(1)
  await expect(
    page.getByRole('checkbox', { name: 'Logical Attributes (1)', exact: true }),
  ).toBeChecked()
  await page.reload()
  await expect(
    page.getByRole('checkbox', { name: 'Logical Attributes (1)', exact: true }),
  ).toBeChecked()
  const attribute = items.find((item) => item.entity_type === 'logical_attribute')
  state.items.push(...Array.from({ length: 20 }, (_, index) => ({ ...attribute, id: 100 + index })))
  await page.goto('/#search?q=customer&type=logical-attributes&domain_ids=11&page=2')
  await expect(page.locator('.universal-result-row')).toHaveCount(1)
  expect(
    state.requests.some(
      (url) =>
        url.searchParams.get('offset') === '20' &&
        url.searchParams.get('entity_type') === 'logical_attribute',
    ),
  ).toBe(true)
  await page.reload()
  await expect(page.locator('.universal-result-row')).toHaveCount(1)
  expect(page.url()).toContain('page=2')
})

test('Data Domain and Application Domain filters stay independent in bookmarks and suggestions', async ({
  page,
}) => {
  // The two domain families keep separate selected values and server parameters through navigation.
  const state = await fixture(page)
  await page.goto('/#search?q=customer&type=logical-attributes')
  const governance = page.getByRole('region', { name: 'Data Domain filters', exact: true })
  const application = page.getByRole('region', { name: 'Application Domain filters', exact: true })
  await governance.locator('#search-domain-trigger').click()
  const domainMenu = page.getByRole('dialog', { name: 'Filter by data domain', exact: true })
  await domainMenu.getByRole('checkbox', { name: /^Customer\b/ }).check()
  await page.keyboard.press('Escape')
  expect(new URLSearchParams(page.url().split('?')[1]).getAll('domain_ids')).toEqual(['11'])
  expect(page.url()).not.toContain('application_domain_ids')
  await application.getByRole('checkbox', { name: /^Customer application/ }).check()
  await expect(page.locator('.universal-result-row')).toHaveCount(1)
  await page.reload()
  await governance.locator('#search-domain-trigger').click()
  await expect(domainMenu.getByRole('checkbox', { name: /^Customer\b/ })).toBeChecked()
  await page.keyboard.press('Escape')
  await expect(application.getByRole('checkbox', { name: /^Customer application/ })).toBeChecked()
  const input = page.getByRole('combobox', { name: 'Search the Marketplace', exact: true })
  await input.fill('customer policy')
  await page.clock.runFor(270)
  await expect(page.locator('.marketplace-typeahead__option')).toHaveCount(1)
  const request = state.requests.filter((url) => url.pathname.endsWith('/suggestions')).at(-1)
  expect(request.searchParams.getAll('domain_ids')).toEqual(['11'])
  expect(request.searchParams.getAll('application_domain_ids')).toEqual(['21'])
  await input.press('Escape')
  await page.locator('#navigation-search-scope').click()
  await page.getByRole('option', { name: 'Business Rules', exact: true }).click()
  expect(page.url()).toContain('domain_ids=11')
  expect(page.url()).not.toContain('application_domain_ids')
  await expect(application).toHaveCount(0)
})

test('Application Domain option search can recover from an empty match', async ({ page }) => {
  // Searching filter labels never hides the control needed to clear the wording.
  await fixture(page)
  await page.goto('/#search?q=customer&type=logical-attributes')
  const application = page.getByRole('region', { name: 'Application Domain filters', exact: true })
  const input = page.getByRole('searchbox', { name: 'Search Application Domains', exact: true })
  await input.fill('not an application')
  await expect(application).toBeVisible()
  await expect(application).toContainText('No matching Application Domains.')
  await input.clear()
  await expect(application.getByRole('checkbox')).toHaveCount(1)
})

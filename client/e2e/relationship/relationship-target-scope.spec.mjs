import { test, expect } from '../fixtures/browser.mjs'

const person = {
  id: 1,
  username: 'alex',
  firstname: 'Alex',
  lastname: 'Example',
  email: 'alex@example.test',
  role: 'admin',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const sourceGlossary = {
  id: 20,
  name: 'Applications & Services',
  description: 'Applications and their components.',
  domain_id: 10,
  glossary_owner_id: 1,
  status: 'public',
  allow_incoming_cross_glossary_relationships: true,
  allow_outgoing_cross_glossary_relationships: true,
}
const customerGlossary = {
  ...sourceGlossary,
  id: 21,
  name: 'Customer & Party',
  description: 'Terms about customers, parties and their roles.',
  allow_outgoing_cross_glossary_relationships: false,
}
const productGlossary = {
  ...sourceGlossary,
  id: 22,
  name: 'Product',
  description: 'Products offered by the organisation.',
  allow_outgoing_cross_glossary_relationships: false,
}
const sourceTerm = {
  id: 30,
  glossary_id: 20,
  parent_id: null,
  name: 'Application',
  definition: 'A software application.',
  status: 'published',
  archived: false,
  current: true,
  version: 1,
  business_term_owner_id: 1,
  published_revision_id: 80,
  working_revision_id: null,
  row_version: 1,
  created_at: '2026-10-01T10:00:00',
  updated_at: '2026-10-01T10:00:00',
}
const targets = [
  {
    ...sourceTerm,
    id: 41,
    glossary_id: 21,
    name: 'Customer',
    definition: 'A person or organisation that receives a product or service.',
  },
  {
    ...sourceTerm,
    id: 42,
    glossary_id: 22,
    name: 'Product component',
    definition: 'A reusable element that forms part of a product.',
  },
]
const relationshipType = {
  id: 5,
  glossary_id: 20,
  key: 'uses',
  label: 'uses',
  description: '',
  inverse_label: 'is used by',
  hierarchical: false,
  acyclic: false,
  allow_self: false,
  state: 'active',
  retired_at: null,
  retired_by_id: null,
  created_by_id: 1,
  updated_by_id: 1,
  row_version: 1,
  created_at: '2026-10-01T10:00:00',
  updated_at: '2026-10-01T10:00:00',
}

test('searches relationship targets across selected glossaries and clears out-of-scope targets', async ({
  page,
}, testInfo) => {
  // Deterministic catalogue responses make scope changes and their search requests observable.
  const requestedScopes = []
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    if (path === '/api/config/public')
      return route.fulfill({
        json: { access_mode: 'private', authentication_enabled: true, registration_enabled: true },
      })
    if (path === '/api/auth/session') return route.fulfill({ json: person })
    if (path === '/api/business-terms/30') return route.fulfill({ json: sourceTerm })
    if (path === '/api/business-terms/30/published')
      return route.fulfill({
        json: {
          id: 80,
          business_term_id: 30,
          revision_number: 1,
          parent_revision_id: null,
          name: sourceTerm.name,
          definition: sourceTerm.definition,
          change_reason: null,
          state: 'published',
          created_by_id: 1,
          created_at: sourceTerm.created_at,
          published_by_id: 1,
          published_at: sourceTerm.created_at,
          properties: [],
        },
      })
    if (path === '/api/authorization/capabilities') {
      const resourceType = url.searchParams.get('resource_type')
      return route.fulfill({
        json: {
          resource_type: resourceType,
          edit: true,
          publish: true,
          manage_relationships: true,
          manage_ownership: false,
        },
      })
    }
    if (path === '/api/glossaries' && request.method() === 'GET')
      return route.fulfill({ json: [sourceGlossary, customerGlossary, productGlossary] })
    if (path === '/api/glossaries/20/relationship-types')
      return route.fulfill({ json: [relationshipType] })
    if (path === '/api/business-terms/30/relationships') return route.fulfill({ json: [] })
    if (path === '/api/glossaries/relationship-targets') {
      const query = url.searchParams.get('q')?.toLocaleLowerCase() ?? ''
      const excluded = new Set(url.searchParams.getAll('exclude_ids'))
      const results = [customerGlossary, productGlossary].filter(
        (glossary) =>
          !excluded.has(String(glossary.id)) &&
          (!query ||
            `${glossary.name} ${glossary.description}`.toLocaleLowerCase().includes(query)),
      )
      return route.fulfill({
        json: results.map((glossary) => ({
          id: glossary.id,
          name: glossary.name,
          description: glossary.description,
          business_term_count: glossary.id === 21 ? 56 : 24,
          is_current_glossary: false,
        })),
      })
    }
    if (path === '/api/business-terms/relationship-targets') {
      const scope = url.searchParams.getAll('target_glossary_id')
      requestedScopes.push(scope)
      const query = url.searchParams.get('q')?.toLocaleLowerCase() ?? ''
      return route.fulfill({
        json: targets.filter(
          (term) =>
            scope.includes(String(term.glossary_id)) &&
            term.name.toLocaleLowerCase().includes(query),
        ),
      })
    }
    return route.fulfill({ json: [] })
  })

  await page.goto('/#business-terms/30/edit')
  const addRelationship = page.getByRole('button', { name: 'Add relationship', exact: true })
  await expect(addRelationship).toBeVisible()
  await addRelationship.click()
  await expect(page.getByText('Search in glossaries', { exact: true })).toBeVisible()
  await expect(page.locator('.target-picker__scope-chip').first()).toContainText(
    'Applications & Services',
  )
  await expect(
    page.getByRole('button', { name: 'Remove Applications & Services from search scope' }),
  ).toHaveCount(0)

  await page.getByRole('combobox', { name: 'Relationship type' }).click()
  await page.getByRole('option', { name: /uses/ }).click()
  await page.getByRole('button', { name: 'Add other glossaries' }).click()
  const glossarySearch = page.getByRole('combobox', { name: 'Search glossaries' })
  await glossarySearch.fill('Customer')
  const customerOption = page.getByRole('option', { name: /Customer & Party/ })
  await expect(customerOption).toContainText('56 business terms')
  await customerOption.click()
  await expect(
    page.getByRole('button', { name: 'Remove Customer & Party from search scope' }),
  ).toBeVisible()
  await expect(page.getByRole('button', { name: 'Add other glossaries' })).toBeVisible()

  await glossarySearch.fill('')
  await expect(page.getByRole('option', { name: /Product/ })).toContainText('24 business terms')
  await page.getByRole('option', { name: /Product/ }).click()
  await expect(page.getByRole('button', { name: 'Remove Product from search scope' })).toBeVisible()

  await page.getByRole('searchbox', { name: 'Search target terms' }).fill('Product')
  const productTarget = page.getByRole('radio', { name: 'Select Product component from Product' })
  await expect(productTarget).toBeVisible()
  await productTarget.check()
  const titleColor = await page
    .locator('.target-picker__option--selected .target-picker__title')
    .evaluate((element) => getComputedStyle(element).color)
  const primaryTextColor = await page
    .locator('.target-picker legend')
    .evaluate((element) => getComputedStyle(element).color)
  expect(titleColor).toBe(primaryTextColor)
  await expect(page.locator('.relationship-preview__sentence')).toContainText(
    'Application — uses → Product component',
  )
  await expect(page.locator('.relationship-preview__target')).toContainText(
    'Applications & Services',
  )
  await expect(page.locator('.relationship-preview__target')).toContainText('Product')
  await expect.poll(() => requestedScopes.at(-1)).toEqual(['20', '21', '22'])
  await page.screenshot({
    path: testInfo.outputPath('relationship-target-scope.png'),
    fullPage: true,
  })

  await page.getByRole('button', { name: 'Remove Product from search scope' }).click()
  await expect(page.locator('.relationship-preview__target')).toHaveCount(0)
  await expect.poll(() => requestedScopes.at(-1)).toEqual(['20', '21'])

  for (const theme of ['light', 'dark']) {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
    const dimensions = await page.evaluate(() => ({
      viewport: document.documentElement.clientWidth,
      content: document.documentElement.scrollWidth,
    }))
    expect(dimensions.content).toBeLessThanOrEqual(dimensions.viewport)
    await expect(
      page.getByRole('button', { name: 'Remove Customer & Party from search scope' }),
    ).toBeVisible()
    await page.screenshot({
      path: testInfo.outputPath(`relationship-target-scope-${theme}-390.png`),
      fullPage: true,
    })
  }
})

import { mkdir } from 'node:fs/promises'
import { expect, test, privateAccessMode } from '../fixtures/browser.mjs'

const output = process.env.E2E_ARTIFACT_DIR ?? '../test-results/search-sidebar/catalogue'

const guest = {
  id: 7,
  username: 'catalogue-reader',
  firstname: 'Catalogue',
  lastname: 'Reader',
  email: 'reader@example.test',
  role: 'guest',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const person = {
  ...guest,
  id: 23,
  username: 'customer-steward',
  firstname: 'Customer',
  lastname: 'Steward',
}
const caseRecord = {
  id: 12,
  name: 'Customer insight',
  description: 'Understand customer needs.',
  type: 'offensive',
  status: 'active',
  domain_id: 2,
  use_case_owner_id: 23,
}
const glossary = {
  id: 8,
  name: 'Customer vocabulary',
  description: 'Shared business meaning.',
  status: 'private',
  domain_id: 2,
  glossary_owner_id: 23,
  glossary_parent_id: null,
}
const domain = {
  id: 2,
  name: 'Customer',
  description: 'Customer governance.',
  functional_owner_id: 23,
}
const approval = {
  id: 1,
  data_product_id: 4,
  data_product: {
    id: 4,
    name: 'Customer Master',
    definition: 'Trusted customer records.',
    type: 'subject-oriented',
    icon: 'database',
    data_product_owner_id: 23,
  },
  domain,
  data_product_owner: person,
  approval_status: 'pending',
  approval_comment: null,
  approved_or_rejected_at: null,
  decision_actor_user_id: null,
  decision_actor: null,
  is_admin_override: false,
}
const contract = {
  id: 42,
  status: 'proposed',
  use_case_id: 12,
  use_case: caseRecord,
  // The contract grants access for one Activity within the parent Use Case.
  use_case_activity_id: 1,
  use_case_activity: {
    id: 1,
    name: 'Customer retention analysis',
    description: 'Identify retention trends.',
  },
  requested_by: person,
  purpose: 'Understand customer retention',
  justification: 'Improve customer experience',
  created_at: '2026-10-20T09:00:00Z',
  updated_at: '2026-10-20T09:00:00Z',
  start_date: '2026-11-01',
  end_date: null,
  approval_summary: { total: 1, pending: 1, approved: 0, rejected: 0 },
  data_products: [approval],
}

async function catalogue(page, { admin = false, failOnce = false, empty = false } = {}) {
  // Transport fixtures model an unrelated guest reading another person's catalogue records.
  const calls = []
  const errors = []
  let failed = false
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace(/^\/api/, '')
    calls.push({ path, method: route.request().method() })
    let body = []
    if (path === '/auth/session') body = { ...guest, role: admin ? 'admin' : 'guest' }
    else if (path.startsWith('/authorization/capabilities')) {
      const capabilities = {
        resource_type: url.searchParams.get('resource_type'),
        create: admin,
        edit: admin,
        manage_ownership: admin,
      }
      body = path.endsWith('/domains')
        ? { resource_type: capabilities.resource_type, items: [{ resource_id: 2, capabilities }] }
        : capabilities
    } else if (path === '/search')
      body = {
        query: 'customer',
        total: empty ? 0 : 1,
        counts: {
          data_assets: 0,
          data_products: 0,
          business_terms: 0,
          domains: 0,
          use_cases: 0,
          glossaries: 0,
          users: empty ? 0 : 1,
        },
        results: empty
          ? []
          : [
              {
                entity_type: 'user',
                id: 23,
                title: 'Customer Steward',
                subtitle: person.username,
                domain_id: 2,
                domain_name: 'Customer',
              },
            ],
        facets: { domains: [], source_systems: [], owners: [], statuses: [] },
      }
    else if (path === '/users/23')
      body = {
        user: { ...person, display_name: 'Customer Steward', updated_at: '2026-10-20T09:00:00Z' },
        ...Object.fromEntries(
          [
            'roles_and_responsibilities',
            'data_products',
            'use_cases',
            'data_assets',
            'glossaries',
            'business_terms',
            'source_systems',
          ].map((key) => [key, { items: [], total: 0 }]),
        ),
      }
    else if (path === '/users/identities') body = [guest, person]
    else if (path === '/domains') body = [domain]
    else if (path === '/domains/2') body = domain
    else if (path === '/glossaries') body = admin ? [glossary] : []
    else if (path === '/glossaries/8') {
      if (!admin) return route.fulfill({ status: 404, json: { detail: 'Glossary not found' } })
      body = glossary
    } else if (path === '/glossaries/8/terms') body = { items: [], total: 0, offset: 0, limit: 25 }
    else if (path === '/use-cases') body = { items: [caseRecord], total: 1, offset: 0, limit: 100 }
    else if (path === '/data-use-contracts/summary')
      body = { total: 1, proposed: 1, approved: 0, rejected: 0, implemented: 0 }
    else if (path === '/data-use-contracts/42') body = contract
    else if (path === '/data-use-contracts') {
      if (failOnce && !failed) {
        failed = true
        return route.fulfill({
          status: 503,
          json: { detail: 'Contracts are temporarily unavailable.' },
        })
      }
      body = {
        items: [
          {
            id: 42,
            reference: 'DUC-0042',
            purpose: contract.purpose,
            status: 'proposed',
            use_case: caseRecord,
            use_case_activity: contract.use_case_activity,
            data_products: [{ id: 4, name: 'Customer Master', domain }],
            submitted_by: { id: 23, display_name: 'Customer Steward' },
            submitted_at: contract.created_at,
            start_date: contract.start_date,
            end_date: null,
            approval_summary: contract.approval_summary,
            pending_reviews: [],
          },
        ],
        total: 1,
        page: 1,
        page_size: 25,
        total_pages: 1,
      }
    }
    return route.fulfill({ json: body })
  })
  return { calls, errors }
}

for (const width of [1536, 390]) {
  for (const theme of ['light', 'dark']) {
    test(`guest discovers people and contracts: ${width}px ${theme}`, async ({ page }) => {
      // Validate real navigation and rendered read-only controls across narrow/wide themes.
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1024 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const state = await catalogue(page)
      await privateAccessMode(page)
      await page.goto('/#search?q=customer')
      await page.getByRole('combobox', { name: 'Search scope', exact: true }).click()
      await expect(page.getByRole('option', { name: 'Users', exact: true })).toBeVisible()
      await page.getByRole('combobox', { name: 'Search scope', exact: true }).press('Escape')
      await expect(page.locator('a[href="#users/23"]')).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
        width + 1,
      )
      await mkdir(output, { recursive: true })
      await page.screenshot({
        path: `${output}/search-${width}-${theme}.png`,
        fullPage: true,
      })
      await page.locator('a[href="#users/23"]').click()
      await expect(page).toHaveURL(/#users\/23$/)
      await expect(
        page.getByRole('heading', { name: 'Customer Steward', exact: true }),
      ).toBeVisible()
      await page.screenshot({
        path: `${output}/profile-${width}-${theme}.png`,
        fullPage: true,
      })
      await page.locator('.profile-menu > summary').click()
      await expect(page.getByRole('link', { name: 'Manage users', exact: true })).toHaveCount(0)
      await page.getByRole('link', { name: 'Data Use Contracts', exact: true }).click()
      await expect(page).toHaveURL(/#data-use-contracts$/)
      await expect(
        page.getByRole('heading', { name: 'Data use contracts', exact: true }),
      ).toBeVisible()
      await page.screenshot({
        path: `${output}/catalogue-${width}-${theme}.png`,
        fullPage: true,
      })
      await page.getByRole('link', { name: 'DUC-0042', exact: true }).click()
      await expect(page.getByRole('heading', { name: 'DUC-0042', exact: true })).toBeVisible()
      await expect(page.getByText(contract.justification, { exact: true })).toBeVisible()
      await expect(page.getByRole('button', { name: /Approve|Reject|Implement/ })).toHaveCount(0)
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
        width + 1,
      )
      await page.getByRole('link', { name: 'Data use contracts', exact: true }).first().focus()
      await expect(
        page.getByRole('link', { name: 'Data use contracts', exact: true }).first(),
      ).toBeFocused()
      await page.screenshot({
        path: `${output}/contract-${width}-${theme}.png`,
        fullPage: true,
      })
      expect(state.errors).toEqual([])
      expect(state.calls.every((call) => call.method === 'GET')).toBe(true)
    })
  }
}

test('guest catalogue supports an empty people search and contract retry', async ({ page }) => {
  // Empty and failed reads must remain navigable without turning into permission-denied screens.
  await catalogue(page, { failOnce: true, empty: true })
  await privateAccessMode(page)
  await page.goto('/#search?q=customer')
  await page.getByRole('combobox', { name: 'Search scope', exact: true }).click()
  await expect(page.getByRole('option', { name: 'Users', exact: true })).toBeVisible()
  await page.getByRole('combobox', { name: 'Search scope', exact: true }).press('Escape')
  await privateAccessMode(page)
  await page.goto('/#data-use-contracts')
  await expect(
    page.getByRole('heading', { name: 'Data use contracts could not be loaded' }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Retry contracts', exact: true }).click()
  await expect(page.getByRole('link', { name: 'DUC-0042', exact: true })).toBeVisible()
})

for (const width of [1536, 390]) {
  for (const theme of ['light', 'dark']) {
    test(`private glossary stays hidden from a guest: ${width}px ${theme}`, async ({ page }) => {
      // A known private URL must render a generic error without exposing glossary content or term requests.
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1024 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      const state = await catalogue(page)
      await privateAccessMode(page)
      await page.goto('/#glossary/8')
      await expect(
        page.getByRole('heading', { name: "We couldn't find this page", exact: true }),
      ).toBeVisible()
      await expect(page.getByRole('heading', { name: glossary.name })).toHaveCount(0)
      expect(state.calls.some((call) => call.path === '/glossaries/8/terms')).toBe(false)
      expect(state.errors).toEqual([])
      await page.screenshot({
        path: `${output}/private-denied-${width}-${theme}.png`,
        fullPage: true,
      })
    })

    test(`glossary visibility explains restricted reads: ${width}px ${theme}`, async ({ page }) => {
      // The selector distinguishes open catalogue content from restricted glossary access.
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1024 })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      await catalogue(page, { admin: true })
      await privateAccessMode(page)
      await page.goto('/#glossary/8/edit')
      await expect(page.locator('#glossary-status')).toBeVisible()
      await page.locator('#glossary-status').click()
      await expect(page.getByRole('option', { name: /Private/ })).toContainText(
        'Restricted glossary access.',
      )
      await page.screenshot({
        path: `${output}/glossary-${width}-${theme}.png`,
        fullPage: true,
      })
      await page.screenshot({
        path: `${output}/glossary-${width}-${theme}-viewport.png`,
      })
    })
  }
}

import { expect, test, privateAccessMode } from '../fixtures/browser.mjs'
import { mkdir } from 'node:fs/promises'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

const user = {
  id: 1,
  username: 'admin',
  firstname: 'Directory',
  lastname: 'Administrator',
  email: 'admin@example.test',
  role: 'admin',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const historical = {
  ...user,
  id: 77,
  username: 'retained',
  firstname: 'Retained',
  lastname: 'Owner',
  role: 'guest',
  is_disabled: true,
}
const replacement = {
  ...user,
  id: 2000,
  username: 'zelda',
  firstname: 'Zelda',
  lastname: 'Owner',
  role: 'guest',
}

for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`bounded owner selection preserves historical owners: ${name}`, async ({ page }) => {
    // Drive the real Vue pages with transport fixtures representing a directory larger than the search page.
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (value) => localStorage.setItem('marketplace-appearance', value),
      theme,
    )
    const domain = {
      id: 10,
      name: 'Finance',
      description:
        'Financial performance, planning and regulatory reporting across your organization.',
      functional_owner_id: 77,
      parent_domain_id: null,
      icon: 'chart-no-axes-combined',
    }
    const lookups = [],
      searches = [],
      unexpected = [],
      errors = [],
      saves = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.route('**/api/**', async (route) => {
      const url = new URL(route.request().url())
      const path = url.pathname.replace(/^\/api/, '')
      // Bounded owner lookup checks also resolve installation identity without live reads.
      if (path === '/branding/public')
        return route.fulfill({ json: { ...brandingDefaults, revision: 1 } })
      if (path === '/data-products/ownership-tasks/me/summary')
        return route.fulfill({ json: { open: 0, completed: 0 } })
      if (path === '/data-use-contracts/reviews/me/summary')
        return route.fulfill({ json: { pending: 0, approved: 0, rejected: 0, completed_by_me: 0 } })
      if (path === '/auth/session') return route.fulfill({ json: user })
      // Generation readiness is a shell concern, separate from bounded owner lookups.
      if (path === '/agent/readiness')
        return route.fulfill({ json: { ready: false, reason: 'missing_credentials' } })
      if (path === '/authorization/capabilities')
        return route.fulfill({
          json: {
            resource_type: url.searchParams.get('resource_type'),
            edit: true,
            create: true,
            manage_ownership: true,
          },
        })
      if (path === '/auth/providers')
        return route.fulfill({ json: { local: true, microsoft: false } })
      if (path === '/marketplace-activities/recent') return route.fulfill({ json: [] })
      if (['/domains', '/admin/domains'].includes(path)) return route.fulfill({ json: [domain] })
      if (path === '/users/identities') {
        const ids = url.searchParams.getAll('ids').map(Number)
        expect(ids.length).toBeLessThanOrEqual(100)
        lookups.push(ids)
        return route.fulfill({
          json: [user, historical, replacement].filter((person) => ids.includes(person.id)),
        })
      }
      if (path === '/users/search') {
        expect(url.searchParams.get('limit')).toBe('20')
        expect(url.searchParams.get('active')).toBe('true')
        const query = url.searchParams.get('search') ?? ''
        searches.push(query)
        if (query === 'error')
          return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
        const people = query.toLowerCase().includes('zelda')
          ? [replacement]
          : query
            ? []
            : Array.from({ length: 20 }, (_, index) => ({
                id: index + 2,
                firstname: 'Owner',
                lastname: String(index + 2),
                email: `owner${index + 2}@example.test`,
              }))
        return route.fulfill({
          json: {
            items: people.map((person) => ({
              id: person.id,
              display_name: `${person.firstname} ${person.lastname}`,
              email: person.email,
            })),
            total: query ? people.length : 2000,
          },
        })
      }
      if (path === '/domains/10' && route.request().method() === 'PUT') {
        const body = route.request().postDataJSON()
        saves.push(body)
        Object.assign(domain, body)
        return route.fulfill({ json: domain })
      }
      unexpected.push(path)
      return route.fulfill({ status: 404, json: { detail: 'Unexpected fixture route' } })
    })
    await privateAccessMode(page)
    await page.goto('/#admin/domains')
    await expect(page.getByText('Retained Owner', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Edit Finance', exact: true }).click()
    const control = page.locator('#domain-owner')
    await expect(control).toContainText('Retained Owner')
    const artifacts = process.env.E2E_ARTIFACT_DIR ?? '/tmp/marketplace-directory-visual'
    await mkdir(artifacts, { recursive: true })
    await page.screenshot({ path: `${artifacts}/${name}-form.png`, fullPage: true })
    await control.click()
    await expect(page.locator('#domain-owner-listbox [role="option"]')).toHaveCount(20)
    const search = page.locator('#domain-owner-search')
    await search.fill('missing')
    await expect(page.getByText('No options found', { exact: true })).toBeVisible()
    await search.fill('error')
    await expect(
      page.getByText('Options could not be loaded. Your search is kept.', { exact: true }),
    ).toBeVisible()
    await search.fill('Zelda')
    await expect(page.getByRole('option', { name: /Zelda Owner/ })).toBeVisible()
    await expect(control).toContainText('Retained Owner')
    const bounds = await control.boundingBox()
    expect(bounds.x).toBeGreaterThanOrEqual(0)
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
    await page.screenshot({ path: `${artifacts}/${name}-search.png`, fullPage: true })
    await search.press('Enter')
    await expect(control).toContainText('Zelda Owner')
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    await expect.poll(() => saves.length).toBe(1)
    expect(saves[0].functional_owner_id).toBe(2000)
    expect(lookups.flat().every((id) => [77, 2000].includes(id))).toBe(true)
    expect(searches).toContain('Zelda')
    expect(unexpected).toEqual([])
    expect(errors).toEqual([])
    await expect(page.locator('tbody .user-link')).toContainText('Zelda Owner')
    // Catalogue tables deliberately scroll horizontally; validate the changed owner control itself.
  })
}

for (const [route, field] of [
  ['glossary/create', 'glossary-owner'],
  ['glossary/20/business-terms/create', 'business-term-owner'],
  ['use-cases/create', 'use-case-owner'],
]) {
  test(`remote owner selection in ${route}`, async ({ page }) => {
    // Exercise the shared field inside every remaining owner form without downloading a directory.
    await page.setViewportSize({ width: 390, height: 844 })
    await page.addInitScript(() => localStorage.setItem('marketplace-appearance', 'dark'))
    const errors = [],
      unexpected = []
    page.on('pageerror', (error) => errors.push(error.message))
    const domain = {
      id: 10,
      name: 'Finance',
      description: 'Finance data',
      functional_owner_id: 1,
      icon: 'chart-no-axes-combined',
      parent_domain_id: null,
    }
    const glossary = {
      id: 20,
      name: 'Finance terms',
      description: 'Shared definitions',
      domain_id: 10,
      glossary_owner_id: 1,
      status: 'public',
      glossary_parent_id: null,
    }
    await page.route('**/api/**', async (intercepted) => {
      const url = new URL(intercepted.request().url())
      const path = url.pathname.replace(/^\/api/, '')
      if (path === '/branding/public')
        return intercepted.fulfill({ json: { ...brandingDefaults, revision: 1 } })
      const capabilities = {
        resource_type: url.searchParams.get('resource_type'),
        create: true,
        edit: true,
        publish: true,
        manage_ownership: true,
      }
      if (path === '/data-products/ownership-tasks/me/summary')
        return intercepted.fulfill({ json: { open: 0, completed: 0 } })
      if (path === '/data-use-contracts/reviews/me/summary')
        return intercepted.fulfill({
          json: { pending: 0, approved: 0, rejected: 0, completed_by_me: 0 },
        })
      if (path === '/auth/providers' && intercepted.request().method() === 'GET')
        return intercepted.fulfill({ json: { local: true, microsoft: false, google: false } })
      if (path === '/auth/session') return intercepted.fulfill({ json: user })
      // Authoring remains manual when the generation provider is not configured.
      if (path === '/agent/readiness')
        return intercepted.fulfill({ json: { ready: false, reason: 'missing_credentials' } })
      if (path === '/authorization/capabilities') return intercepted.fulfill({ json: capabilities })
      if (path === '/authorization/capabilities/domains')
        return intercepted.fulfill({
          json: {
            resource_type: capabilities.resource_type,
            items: [{ resource_id: 10, capabilities }],
          },
        })
      if (path === '/authorization/capabilities/batch')
        return intercepted.fulfill({
          json: {
            resource_type: capabilities.resource_type,
            items: [{ resource_id: 20, capabilities }],
          },
        })
      if (path === '/use-cases/strategic-drivers') return intercepted.fulfill({ json: [] })
      if (path === '/glossaries/20/terms')
        return intercepted.fulfill({ json: { items: [], total: 0 } })
      if (path === '/domains') return intercepted.fulfill({ json: [domain] })
      if (path === '/glossaries') return intercepted.fulfill({ json: [glossary] })
      if (path === '/users/identities')
        return intercepted.fulfill({
          json: [user].filter((person) =>
            url.searchParams.getAll('ids').includes(String(person.id)),
          ),
        })
      if (path === '/users/search')
        return intercepted.fulfill({
          json: {
            items: [{ id: 2000, display_name: 'Zelda Owner', email: 'zelda@example.test' }],
            total: 1,
          },
        })
      unexpected.push(path)
      return intercepted.fulfill({ status: 404, json: { detail: 'Unexpected fixture route' } })
    })
    await privateAccessMode(page)
    await page.goto(`/#${route === 'glossary/create' ? 'glossary' : route}`)
    if (route === 'glossary/create')
      await page.getByRole('button', { name: 'Create Glossary', exact: true }).click()
    const owner = page.locator(`#${field}`)
    await expect(owner).toBeEnabled()
    await owner.click()
    await page.locator(`#${field}-search`).fill('Zelda')
    await page.getByRole('option', { name: /Zelda Owner/ }).click()
    await expect(owner).toContainText('Zelda Owner')
    await expect(owner).toBeFocused()
    await page.evaluate(() => window.scrollTo(0, 0))
    if (process.env.E2E_ARTIFACT_DIR)
      await page.screenshot({
        path: `${process.env.E2E_ARTIFACT_DIR}/${field}-mobile-dark.png`,
        fullPage: true,
        animations: 'disabled',
      })
    expect(unexpected).toEqual([])
    expect(errors).toEqual([])
  })
}
